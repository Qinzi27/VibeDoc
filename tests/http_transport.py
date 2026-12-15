"""HTTP integration fixtures. Prefer TCP, even on hosts supporting socketpair."""

import http.client
import json
import socket
import subprocess
import sys
import threading
from contextlib import closing
from unittest import mock

import app


class _PairServer(app.ReusableHTTPServer):
    """Receive each already-connected socket in place of accept(), including in the child."""

    def __init__(self, address, handler, control):
        super().__init__(address, handler, bind_and_activate=False)
        self.socket.close()
        self.socket = control

    def get_request(self):
        _, fds, _, _ = socket.recv_fds(self.socket, 1, 1)
        if not fds:
            raise ConnectionAbortedError("HTTP fixture control channel closed")
        client = socket.socket(fileno=fds[0])
        self.socket.sendall(b"+")
        return client, ("127.0.0.1", 0)


class LocalHTTP:
    """Run the production handler, HTTP parser and proxy without requiring a free port."""

    def __init__(self, add_cleanup):
        self._senders = {}
        self._cleanup = add_cleanup
        try:
            server = app.ReusableHTTPServer(("127.0.0.1", 0), app.VibeDocRequestHandler)
        except PermissionError:
            if not hasattr(socket, "send_fds"):
                raise
            print("Loopback bind denied. Using socketpair for HTTP integration tests.", file=sys.stderr)
            address = ("127.0.0.1", 18080)
            server = _PairServer(address, app.VibeDocRequestHandler, self._channel(address))
            send_request = http.client.HTTPConnection.request

            def send(connection, *args, **kwargs):
                sender = self._senders.get((connection.host, connection.port))
                if sender is None:
                    return send_request(connection, *args, **kwargs)
                connection.sock, peer = socket.socketpair()
                with peer:
                    connection.sock.settimeout(connection.timeout)
                    # Queue these small fixture requests before handing off the
                    # socket. Guards may reject headers without reading a body.
                    send_request(connection, *args, **kwargs)
                    socket.send_fds(sender, [b"+"], [peer.fileno()])
                    # macOS needs the descriptor kept open until recvmsg completes.
                    if sender.recv(1) != b"+":
                        raise ConnectionError("Fixture did not accept the socket")

            patch = mock.patch.object(http.client.HTTPConnection, "request", send)
            patch.start()
            add_cleanup(patch.stop)

        self.port = server.server_address[1]
        add_cleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        add_cleanup(thread.join, 5)
        add_cleanup(server.shutdown)

    def _channel(self, address):
        sender, receiver = socket.socketpair()
        sender.settimeout(10)
        self._senders[address] = sender
        self._cleanup(sender.close)
        return receiver

    def start_agent(self, args, **kwargs):
        command = [sys.executable, "-u"]
        if not self._senders:
            return subprocess.Popen(command + [str(app.ROOT_DIR / "app.py")] + args, **kwargs)

        # Distinct logical port so requests must still traverse the local proxy.
        port = 18081
        with self._channel(("127.0.0.1", port)) as control:
            fd = control.fileno()
            return subprocess.Popen(
                command + ["-m", "tests.http_transport", str(fd), "--port", str(port)] + args,
                cwd=app.ROOT_DIR, pass_fds=(fd,), **kwargs,
            )


def request(port, method, path, body=None, headers=None):
    payload = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode("utf-8")
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=10)) as conn:
        conn.request(method, path, body=payload, headers=headers or {})
        with conn.getresponse() as resp:
            raw = resp.read()
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        data = None
    return resp.status, data, raw


if __name__ == "__main__":
    # Test-only process entry point. Keep the actual agent startup, stdin token
    # exchange and EOF watchdog, changing only how it accepts connections.
    control = socket.socket(fileno=int(sys.argv.pop(1)))
    app.ReusableHTTPServer = lambda address, handler: _PairServer(address, handler, control)
    app.main()

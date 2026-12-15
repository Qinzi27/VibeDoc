/* A desktop-owned preference, separate from the project and from document saves.
   All writes for one workspace are serialized, including switches of map scope. */
window.VibeMapLayout = (function () {
  const url = "/api/workspace/project-map/layout";
  const scopes = ["workspace","repo"];

  async function open(path, remoteSession, notify) {
    let id, scope = "workspace", sending = false, timer;
    const layouts = new Map(), pending = new Map(), status = new Map(), undo = new Map();
    const display = (key, value) => { status.set(key, value); notify(); };

    async function load() {
      try {
        const response = await fetch(url, {cache:"no-store"});
        if (!response.ok) return false;
        const data = await response.json();
        if (!data.ok || data.workspace_path !== path || data.remote_session !== remoteSession ||
            !/^[0-9a-f]{64}$/.test(data.layout_id) || !scopes.includes(data.scope) || !data.layouts) return false;
        id = data.layout_id;
        if (!pending.size) scope = data.scope;
        for (const key of scopes) {
          const layout = data.layouts[key];
          if (layout && !Object.prototype.hasOwnProperty.call(pending.get(key) || {},"layout")) {
            layouts.set(key, layout);
            status.set(key, "restored");
          }
        }
        return true;
      } catch (_) { return false; }
    }

    async function flush() {
      if (timer) { clearTimeout(timer); timer = null; }
      if (!id || sending || !pending.size) return;
      const [key, change] = pending.entries().next().value;
      pending.delete(key);
      sending = true;
      try {
        const body = JSON.stringify({layout_id:id, scope:key, ...change});
        const response = await fetch(url, {method:"POST",headers:{"Content-Type":"application/json"},
          body,keepalive:body.length < 16000});
        if (!response.ok) throw new Error("Layout not saved");
        const data = await response.json();
        if (!data.ok || data.layout_id !== id || data.scope !== key) throw new Error("Layout mismatch");
        if (!pending.has(key)) display(key, change.layout === null ? "reset" : layouts.has(key) ? "saved" : "auto");
      } catch (_) {
        // Never let an older acknowledgement overwrite the latest local arrangement.
        if (!pending.has(key)) display(key,"failed");
      } finally {
        sending = false;
        if (!timer && pending.size) void flush();
      }
    }

    function save(key, layout, continuous = false) {
      scope = key;
      if (layout !== undefined) {
        if (layout === null && layouts.has(key)) undo.set(key,layouts.get(key));
        if (layout === null) layouts.delete(key);
        else { undo.delete(key); layouts.set(key,layout); }
      }
      const change = layout === undefined ? pending.get(key) || {} : {layout};
      // Reinsertion keeps the last chosen scope last, even for rapid A → B → A.
      pending.delete(key);
      pending.set(key,change);
      display(key, id ? "saving" : "offline");
      if (!id) return;
      if (timer) clearTimeout(timer);
      if (continuous) timer = setTimeout(flush,150);
      else void flush();
    }

    await load();
    return {
      path,remoteSession,
      get scope() { return scope; },
      get: key => layouts.get(key) || null,
      status: key => id ? status.get(key) || "auto" : "offline",
      canUndo: key => undo.has(key),
      undo(key) { if (undo.has(key)) save(key,undo.get(key)); },
      select(key) {
        // A scope update must not turn a previously failed write into a success.
        if (["failed","saving"].includes(status.get(key))) save(key,layouts.get(key) || null);
        else save(key);
      },
      async retry(key) {
        if (!id && !await load()) return false;
        if (status.get(key) === "failed") save(key,layouts.get(key) || null);
        else void flush();
        return true;
      },
      save,flush,
    };
  }
  return {open};
})();

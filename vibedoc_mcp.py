# -*- coding: utf-8 -*-
"""
VibeDoc zero-dependency stdio MCP Server CLI entrypoint.

Usage:
    python3 vibedoc_mcp.py --workspace /path/to/project
    python3 -m vibedoc_mcp --workspace /path/to/project
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

from core.arch_engine import ArchEngineError
from core.mcp_server import VibeDocMCPServer
from core.platform_utils import configure_stdio_utf8


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="VibeDoc stdio MCP server (architecture map, impact, preflight, @AI:* boundaries, review proposals)"
    )
    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path.cwd(),
        help="Workspace root directory pinned for this MCP session (default: current directory)",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Optional override for VibeDoc review store data directory",
    )
    parser.add_argument(
        "--rules",
        type=Path,
        default=None,
        help="Optional explicit architecture rules JSON file (overrides .vibedoc/arch-rules.json)",
    )
    args = parser.parse_args(argv)

    try:
        server = VibeDocMCPServer(
            args.workspace,
            data_dir=args.data_dir,
            rules_path=args.rules,
        )
    except ArchEngineError as exc:
        print(f"[VibeDoc MCP] {exc.code}: {exc.message}", file=sys.stderr)
        return 2

    try:
        return server.serve()
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    configure_stdio_utf8()
    sys.exit(main())

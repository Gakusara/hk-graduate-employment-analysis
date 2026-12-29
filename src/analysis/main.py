"""Command-line entry point that starts the dashboard server."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from . import __version__

DB_PATH_ENV = "ANALYSIS_DB_PATH"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="analysis",
        description="Hong Kong graduate employment analysis dashboard (FastAPI + SQLite).",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind address.")
    parser.add_argument("--port", type=int, default=8000, help="Bind port.")
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help=f"SQLite database path (default: bundled database, or ${DB_PATH_ENV}).",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Reload the server when Python files change (development only).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)

    if args.db is not None:
        os.environ[DB_PATH_ENV] = str(args.db.expanduser().resolve())

    import uvicorn

    uvicorn.run(
        "analysis.api:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()

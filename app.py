#!/usr/bin/env python3
"""MIAL — Music Interactive Analysis Lab: entry point.

Run:
    python app.py

Environment variables:
    MIAL_HOST           interface to bind (default: 127.0.0.1)
    MIAL_PORT           port (default: 8080)
    MIAL_INSTANCE_DIR   directory for uploads, cache and user settings (default: ./instance)
"""

from __future__ import annotations

import os

from mial import create_app

app = create_app()


def main() -> None:
    host = os.environ.get("MIAL_HOST", "127.0.0.1")
    port = int(os.environ.get("MIAL_PORT", "8080"))
    print("========================================")
    print("  MIAL — Music Interactive Analysis Lab")
    print("========================================")
    print(f"Interface: http://{host}:{port}")
    print("========================================")
    app.run(host=host, port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()

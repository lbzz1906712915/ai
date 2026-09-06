#!/usr/bin/env python3
"""Practice backend — API + static front. Address is supplied at runtime by the unified daemon (PRACTICE_BACKEND_ADDRESS).

Entry point (kept): launches the composed handler from :mod:`pycore.handler`
after applying idempotent runtime schema migrations (:mod:`pycore.schema`).

The Python source is now organised as the ``pycore`` package under runtime/;
this file preserves the original launch contract — same filename, same start
behaviour — so the unified daemon and any manual launch keep working unchanged.
"""
import http.server
import os
import pathlib

from pycore import config
from pycore.handler import PracticeHandler
from pycore.schema import ensure_schema

RUNTIME_DIR = config.RUNTIME_DIR
PRACTICE_ROOT = config.PRACTICE_ROOT
DB = config.DB
FRONT_ROOT = config.FRONT_ROOT
HOST, PORT = config.HOST, config.PORT


class ThreadingHTTPServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    os.chdir(str(RUNTIME_DIR))
    if not DB.parent.is_dir():
        DB.parent.mkdir(parents=True, exist_ok=True)
    ensure_schema()
    server = ThreadingHTTPServer((HOST, PORT), PracticeHandler)
    print(
        f"practice backend {HOST}:{PORT} front={FRONT_ROOT}",
        flush=True,
    )
    server.serve_forever()


if __name__ == "__main__":
    main()

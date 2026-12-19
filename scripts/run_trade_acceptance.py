"""Start a disposable local PostgreSQL cluster for FlyGram trade fixture tests."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pgserver
from psycopg.conninfo import conninfo_to_dict, make_conninfo


def main():
    root = Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory(prefix="fly-trade-", dir="/tmp") as scratch:
        # Each run gets an empty database, private directory and Unix socket.
        # Do not consume project DSNs or PostgreSQL option variables.
        saved_pg_env = {key: value for key, value in os.environ.items() if key.startswith("PG")}
        for key in saved_pg_env:
            os.environ.pop(key)
        try:
            with pgserver.get_server(scratch, cleanup_mode="delete") as server:
                fields = conninfo_to_dict(server.get_uri())
                host = Path(fields["host"]).resolve()
                if not host.is_relative_to(Path(scratch).resolve()) or "," in str(host):
                    raise RuntimeError("fixture server must use the new private Unix socket")
                dsn = make_conninfo(host=str(host), port=fields.get("port", "5432"),
                                    dbname="postgres", user=fields.get("user", "postgres"))
                env = {**os.environ, "FLYGRAM_TEST_PG_DSN": dsn}
                subprocess.run(
                    [sys.executable, "-m", "unittest", "discover", "-s", "tests",
                     "-p", "test_native_trades.py", "-v"],
                    cwd=root, env=env, check=True, timeout=90,
                )
        finally:
            os.environ.update(saved_pg_env)


if __name__ == "__main__":
    main()

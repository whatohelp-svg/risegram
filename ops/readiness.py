#!/usr/bin/env python3
"""Read-only FlyGram HTTP liveness and local PostgreSQL archive checks."""

import argparse
import hashlib
import http.client
import re
import sys
import subprocess
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from pathlib import Path

# Fixed public URLs: no credentials, redirects, arbitrary URL input or body output.
ENDPOINTS = (
    ("portal", "flygram15.up.railway.app", "/"),
    ("mtproto-http-health", "flygram15-mtproto.up.railway.app", "/healthz"),
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_status(host, path, timeout):
    request = Request(f"https://{host}{path}", headers={"User-Agent": "FlyGram-Readiness/1"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
            return response.status
    except HTTPError as error:
        with error:
            return error.code


def probe(timeout, check=http_status):
    ok = True
    for name, host, path in ENDPOINTS:
        try:
            status = check(host, path, timeout)
        except (OSError, http.client.HTTPException):
            print(f"{name}: connection failed")
            ok = False
            continue
        print(f"{name}: HTTP {status}")
        ok = ok and status == 200
    return ok


def verify_archive(path, expected, timeout, runner=subprocess.run):
    """Check identity, and read the full archive using pg_restore without a database."""
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        print("archive: expected SHA-256 must be exactly 64 hex digits")
        return False
    try:
        with path.open("rb") as archive:
            if archive.read(5) != b"PGDMP":
                print("archive: expected a PostgreSQL custom-format dump")
                return False
            archive.seek(0)
            digest = hashlib.file_digest(archive, "sha256").hexdigest()
        if digest != expected.lower():
            print("archive: SHA-256 mismatch")
            return False
        # No --dbname: render all SQL to stdout, which is discarded, rather than connecting.
        # The explicit -- protects against paths that resemble command options.
        result = runner(
            ["pg_restore", "--file=-", "--", str(path.resolve())],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            check=False, timeout=timeout,
        )
    except FileNotFoundError:
        print("archive: dump or pg_restore not found")
        return False
    except (OSError, subprocess.TimeoutExpired):
        print("archive: could not finish local verification")
        return False
    if result.returncode:
        print("archive: pg_restore could not read the full dump; check tool version and integrity")
        return False
    print("archive: SHA-256 and full pg_restore decode passed (no database restore performed)")
    return True


def positive_timeout(value):
    seconds = int(value)
    if not 1 <= seconds <= 3600:
        raise argparse.ArgumentTypeError("timeout must be 1 to 3600 seconds")
    return seconds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    health = commands.add_parser("probe")
    health.add_argument("--timeout", type=positive_timeout, default=8)
    backup = commands.add_parser("verify-archive")
    backup.add_argument("dump", type=Path)
    backup.add_argument("--sha256", required=True)
    backup.add_argument("--timeout", type=positive_timeout, default=300)
    args = parser.parse_args()
    if args.command == "probe":
        return 0 if probe(args.timeout) else 1
    return 0 if verify_archive(args.dump, args.sha256, args.timeout) else 1


if __name__ == "__main__":
    sys.exit(main())

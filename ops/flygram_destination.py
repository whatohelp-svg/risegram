"""Parse the direct service URI and pin the approved managed PostgreSQL endpoint."""
import hashlib
import os
import re
import tempfile
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict

_ca_dir = None


def migration_requested():
    return any(os.environ.get("FLYGRAM_AIVEN_" + key)
               for key in ("CA", "URL", "REALM_SHA256", "ENDPOINT_SHA256"))


def destination(uri):
    global _ca_dir
    try:
        cfg = conninfo_to_dict(uri)
    except Exception:
        raise RuntimeError("Invalid Aiven URI") from None
    endpoint = cfg.get("host", "") + ":" + cfg.get("port", "")
    ca = os.getenv("FLYGRAM_AIVEN_CA", "").strip()
    if (not uri.startswith(("postgresql://", "postgres://"))
            or not re.fullmatch(r"[a-z0-9.-]+\.aivencloud\.com:[0-9]+", endpoint)
            or hashlib.sha256(endpoint.encode()).hexdigest() != os.getenv("FLYGRAM_AIVEN_ENDPOINT_SHA256")
            or cfg.get("dbname") != "defaultdb"
            or not cfg.get("user") or not cfg.get("password")
            or cfg.keys() - {"user", "password", "host", "port", "dbname", "sslmode"}
            or any(os.getenv(var) for var in ("PGSERVICE", "PGHOSTADDR", "PGOPTIONS"))
            or not ca.startswith("-----BEGIN CERTIFICATE-----")
            or not ca.endswith("-----END CERTIFICATE-----")
            or "PRIVATE KEY" in ca):
        raise RuntimeError("Unverified Aiven configuration")
    if _ca_dir is None:
        _ca_dir = tempfile.TemporaryDirectory(prefix="flygram-ca-")
    path = Path(_ca_dir.name) / "ca.pem"
    if path.exists() and path.read_text() != ca:
        raise RuntimeError("Changed Aiven CA, restart required")
    if not path.exists():
        path.write_text(ca)
    cfg.update(dbname="flygram_fresh", sslmode="verify-full", sslrootcert=str(path),
               gssencmode="disable")
    return cfg

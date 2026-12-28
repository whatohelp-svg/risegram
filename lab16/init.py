"""Create lab-only credentials once. Do not replace secrets on an existing volume."""
import os
from pathlib import Path
import secrets
path = Path(__file__).resolve().with_name('.env')
with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as out:
    for name in ('DB_PASSWORD', 'REDIS_PASSWORD', 'ADMIN_TOKEN', 'TURN_SECRET'):
        out.write(f'LAB_{name}={secrets.token_hex(32)}\n')
    out.write(f'LAB_CODE={10000 + secrets.randbelow(90000)}\n')

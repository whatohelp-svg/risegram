"""Install bundled FlyGram gifts only in the lab container's loopback admin API."""
import gzip
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from gift_catalog import GIFT_LABELS

PRICES = (15, 15, 25, 25, 50, 50, 50, 50, 100, 100, 100)


def upload(token, fields, data):
    boundary = secrets.token_hex(24)
    metadata = json.dumps(fields)
    payload = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="metadata"\r\n\r\n{metadata}\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="file.tgs"\r\n'
        'Content-Type: application/x-tgsticker\r\n\r\n'
    ).encode() + data + f'\r\n--{boundary}--\r\n'.encode()
    conn = HTTPConnection('127.0.0.1', 2599, timeout=30)
    try:
        conn.request('POST', '/v1/gifts/import', payload, {
            'Content-Type': 'multipart/form-data; boundary=' + boundary,
            'Authorization': 'Bearer ' + token,
        })
        response = conn.getresponse()
        result = json.load(response)
        if response.status != 200 or result.get('status') != 'completed':
            raise RuntimeError(f"Gift {fields['title']} failed, HTTP {response.status}, {result.get('error')}")
    finally:
        conn.close()


def main():
    token = os.environ['LAB_ADMIN_TOKEN']
    offers = []
    for index, ((source, title), stars) in enumerate(zip(GIFT_LABELS.items(), PRICES, strict=True)):
        data = (ROOT / 'data' / 'standard' / (source + '.tgs')).read_bytes()
        animation = json.loads(gzip.decompress(data))
        if not animation['layers'] or animation['op'] <= animation['ip']:
            raise ValueError(title)
        offers.append((source, dict(title=title, stars=stars, convert_stars=(85 * stars + 50) // 100,
                                   sort_order=index, limited=False, enabled=True), data))
    # Stable command IDs make retries safe. Preview every file before publishing any.
    for stage in ('preview', 'create'):
        for source, fields, data in offers:
            fields.update(command_id=f'fly16-standard-{source}-{stage}', dry_run=stage == 'preview',
                          actor='flygram-lab', reason='Install standard lab catalog')
            for attempt in range(60):
                try:
                    upload(token, fields, data)
                    break
                except ConnectionRefusedError:
                    if attempt == 59:
                        raise
                    time.sleep(2)
    print(f'Lab gift catalog ready ({len(offers)} standard offers)')


if __name__ == '__main__':
    main()

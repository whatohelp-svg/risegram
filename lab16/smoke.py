"""Verify only the local lab endpoints. Save the public identity for native builds."""
from base64 import b64encode
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import time

HOST = '127.0.0.1'
WEB = 18086
ORIGIN = f'http://{HOST}:{WEB}'
INFO = '/owpengram/server-info'


def request(port, path, expected=200, origin=None):
    conn = HTTPConnection(HOST, port, timeout=5)
    headers = {}
    if origin:
        headers = {'Origin': origin, 'Connection': 'Upgrade', 'Upgrade': 'websocket',
                   'Sec-WebSocket-Version': '13', 'Sec-WebSocket-Protocol': 'binary',
                   'Sec-WebSocket-Key': b64encode(os.urandom(16)).decode()}
    try:
        conn.request('GET', path, headers=headers)
        res = conn.getresponse()
        if res.status != expected:
            raise RuntimeError(f'{port}{path} expected {expected}, received {res.status}')
        if expected == 101 and res.getheader('Upgrade', '').lower() != 'websocket':
            raise RuntimeError('No WebSocket upgrade')
        return res.read(65536)
    finally:
        conn.close()


def check():
    for attempt in range(60):
        try:
            direct = json.loads(request(2398, INFO))
            proxied = json.loads(request(WEB, INFO))
            break
        except (OSError, RuntimeError):
            if attempt == 59:
                raise
            time.sleep(2)
    if direct != proxied or direct['dc_id'] != 2:
        raise RuntimeError('Wrong server identity or DC')
    key = direct['rsa_public_key_pem'].strip()
    if not key.startswith('-----BEGIN RSA PUBLIC KEY-----') or not key.endswith('-----END RSA PUBLIC KEY-----'):
        raise RuntimeError('Expected a public RSA key')
    if b'<title>FlyGram Web' not in request(WEB, '/'):
        raise RuntimeError('Unexpected web client')
    request(WEB, '/COPYING.txt')
    if not request(WEB, '/flygram-web-source.tar.gz').startswith(b'\x1f\x8b'):
        raise RuntimeError('Missing GPL source')
    for suffix in ['', '_premium', '_test', '_test_premium']:
        request(WEB, '/apiws' + suffix, 101, ORIGIN)
    request(WEB, '/apiws', 403, 'https://example.invalid')
    dest = Path(__file__).resolve().parent / 'out' / 'server.pub.pem'
    dest.parent.mkdir(exist_ok=True)
    if dest.exists() and dest.read_text().strip() != key:
        raise RuntimeError('Server key changed. Check the native volume before replacing the pin.')
    dest.write_text(key + '\n')
    print(f'OK: Web, GPL source, DC 2, WebSockets and origin check. Public key in {dest}')


if __name__ == '__main__':
    check()

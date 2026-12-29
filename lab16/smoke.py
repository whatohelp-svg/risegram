"""Verify only the local lab endpoints. Save the public identity for native builds."""
from base64 import b64encode
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import struct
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


def check_brand():
    for path in ('/site.webmanifest', '/site_apple.webmanifest'):
        manifest = json.loads(request(WEB, path))
        if manifest.get('name') != 'FlyGram Web' or manifest.get('short_name') != 'FlyGram':
            raise RuntimeError(f'Wrong FlyGram name in {path}')
        if not manifest.get('icons'):
            raise RuntimeError(f'Missing icons in {path}')
        for icon in manifest['icons']:
            data = request(WEB, '/' + icon['src'].lstrip('/'))
            if not data.startswith(b'\x89PNG\r\n\x1a\n') or data[12:16] != b'IHDR':
                raise RuntimeError(f'Expected PNG icon in {path}')
            w, h = struct.unpack('>II', data[16:24])
            if f'{w}x{h}' != icon['sizes']:
                raise RuntimeError(f'Wrong dimensions for {icon["src"]}')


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
    if direct.get('name') != 'FlyGram' or not direct.get('has_icon'):
        raise RuntimeError('Wrong FlyGram server name or missing icon')
    icon = request(WEB, '/owpengram/server-icon')
    if not icon.startswith(b'\x89PNG\r\n\x1a\n') or icon != request(2398, '/owpengram/server-icon'):
        raise RuntimeError('Unexpected server icon')
    key = direct['rsa_public_key_pem'].strip()
    if not key.startswith('-----BEGIN RSA PUBLIC KEY-----') or not key.endswith('-----END RSA PUBLIC KEY-----'):
        raise RuntimeError('Expected a public RSA key')
    if b'<title>FlyGram Web' not in request(WEB, '/'):
        raise RuntimeError('Unexpected web client')
    check_brand()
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
    # Only this public file is mounted into the unprivileged check container.
    dest.chmod(0o644)
    print(f'OK: FlyGram Web, PWA icons, GPL source, DC 2, WebSockets and origin check. Public key in {dest}')


if __name__ == '__main__':
    check()

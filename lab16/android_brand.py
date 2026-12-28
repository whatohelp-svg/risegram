"""Local FlyGram artwork and display strings for the Android test client."""
from pathlib import Path
import re
from shutil import copyfile

ASSETS = Path(__file__).resolve().parent


def apply(root):
    res = root / 'TMessagesProj/src/main/res'
    for icon in ('background', 'foreground'):
        name = f'flygram_launcher_{icon}.xml'
        copyfile(ASSETS / name, res / 'drawable' / name)
    artwork = ASSETS / 'flygram_launcher_art.png'
    copyfile(artwork, res / 'drawable-nodpi/server_owpengram.png')
    for name in ('ic_launcher', 'ic_launcher_round'):
        icon = res / 'mipmap-anydpi-v26' / (name + '.xml')
        icon.write_text(icon.read_text()
                        .replace('@color/ic_launcher_background', '@drawable/flygram_launcher_background')
                        .replace('@mipmap/ic_launcher_foreground', '@drawable/flygram_launcher_foreground'))
        for legacy in res.glob(f'mipmap-*/{name}.webp'):
            copyfile(artwork, legacy.with_suffix('.png'))
            legacy.unlink()
    # Only change user-facing values, preserving resource IDs, URLs and attribution.
    def display(m):
        body = m[2]
        if any(word in body.lower() for word in ('github.', '://', 'license', 'copyright', 'open source')):
            return m[0]
        return m[1] + body.replace('OwpenGram', 'FlyGram') + m[3]
    for strings in res.glob('values*/strings.xml'):
        data = strings.read_text()
        branded = re.sub(r'(<string\s[^>]*>)(.*?)(</string>)', display, data, flags=re.S)
        if strings.parent.name in ('values', 'values-ru'):
            text = ('Тестовая версия 16.0. Для входа нужен сервер FlyGram Lab.'
                    if strings.parent.name == 'values-ru' else
                    'Test build 16.0. Sign in with a FlyGram Lab server.')
            branded = re.sub(r'(<string name="Page1Message">).*?</string>',
                             lambda m: m[1] + text + '</string>', branded, flags=re.S)
        if data != branded:
            strings.write_text(branded)

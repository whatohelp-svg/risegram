"""Package the checked-in FlyGram launcher mark for Web and Linux targets."""
from base64 import b64encode
from pathlib import Path
import re
import shutil
import struct
import subprocess
import xml.etree.ElementTree as ET

BASE = Path(__file__).resolve().parent
ART = BASE / 'flygram_launcher_art.png'
VECTOR = BASE / 'flygram_launcher_foreground.xml'
VERSION = 'flygram16'


def image_command():
    tool = shutil.which('magick') or shutil.which('convert')
    if not tool:
        raise RuntimeError('Install ImageMagick to build the Web or Linux icon set')
    return tool


def png(path):
    # Keep dimensions required by the corresponding native or PWA manifest.
    with path.open('rb') as f:
        if f.read(8) != b'\x89PNG\r\n\x1a\n':
            raise ValueError(f'Not a PNG: {path}')
        f.seek(16)
        w, h = struct.unpack('>II', f.read(8))
    if not 1 <= min(w, h) <= max(w, h) <= 2048:
        raise ValueError(f'Unexpected size: {path}')
    size = f'{w}x{h}'
    subprocess.run([image_command(), str(ART), '-resize', size, '-background', 'none',
                    '-gravity', 'center', '-extent', size, '-strip', 'PNG32:' + str(path)], check=True)


def mark(color, width=512):
    key = '{http://schemas.android.com/apk/res/android}pathData'
    paths = ''.join(f'<path d="{p.attrib[key]}"/>' for p in ET.parse(VECTOR).iter('path'))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{width}" '
            f'viewBox="0 0 512 512"><g style="fill:{color};">{paths}</g></svg>\n')


def web_assets(root, edit, url):
    import json
    public = root / 'public'
    images = public / 'assets/img'
    for manifest in ('site.webmanifest', 'site_apple.webmanifest'):
        file = public / manifest
        data = json.loads(file.read_text())
        data.update(name='FlyGram Web', short_name='FlyGram', description='FlyGram 16.0 · Web')
        data.pop('screenshots', None)  # The old store screenshot depicts a different product.
        for icon in data['icons']:
            icon['src'] = icon['src'].split('?')[0] + '?v=' + VERSION
        file.write_text(json.dumps(data, indent=4, ensure_ascii=False) + '\n')
    for name in ('index.html', 'public/browserconfig.xml', 'src/index.ts'):
        edit(root, name, [('?v=owpg1', '?v=' + VERSION)])
    for pattern in ('android-chrome-*.png', 'apple-touch-icon*.png', 'favicon-*.png',
                    'mstile-*.png', 'icon_square_*.png', 'logo_filled_rounded.png', 'logo_512.png'):
        for path in images.glob(pattern):
            png(path)
    for name in ('favicon.ico', 'favicon_unread.ico'):
        subprocess.run([image_command(), str(ART), '-define', 'icon:auto-resize=64,32,16',
                        str(images / name)], check=True)
    (images / 'logo_plain.svg').write_text(mark('#ffffff'))
    encoded = b64encode((images / 'logo_512.png').read_bytes()).decode()
    for name, inset in [('logo.svg', 0), ('logo_filled.svg', 0), ('logo_padded.svg', 6)]:
        size = 160 - 2 * inset
        (images / name).write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="160" height="160" viewBox="0 0 160 160">'
            f'<image x="{inset}" y="{inset}" width="{size}" height="{size}" '
            f'href="data:image/png;base64,{encoded}"/></svg>\n')
    edit(root, 'src/config/owpengram.ts', [('https://github.com/owpengram/owpengram-server', url)])
    edit(root, 'src/lang.ts', [
        ('Open it in the OwpenGram app: [owpengram.org](https://owpengram.org/#download)',
         'Try opening it in FlyGram on another device.'),
        ('https://owpengram.org/#faq', url + '#faq')])
    edit(root, 'src/pages/cards/SignInCard.tsx', [('logo_512.png', 'logo_512.png?v=' + VERSION)])


def desktop_assets(root, edit, url):
    resources = root / 'Telegram/Resources'
    art = resources / 'OwpenGram/art'
    for path in [*art.glob('icon*.png'), art / 'logo_256.png', art / 'logo_256_no_margin.png']:
        png(path)
    icons = resources / 'OwpenGram/icons'
    for path in icons.glob('logo*.png'):
        png(path)
    for name in ('plane_white', 'tray_monochrome', 'tray_monochrome_attention', 'tray_monochrome_mute'):
        path = icons / (name + '.svg')
        color = re.search(r'fill="(#[0-9a-fA-F]{6})"', path.read_text())
        path.write_text(mark(color[1] if color else '#ffffff', 16))
    # Only change displayed text. Keep language keys, source attributions,
    # official Telegram network identity and server-selection protocols intact.
    edit(root, 'Telegram/Resources/langs/lang.strings', [
        ('This is a test OwpenGram server.', 'FlyGram 16.0 test server.'),
        ('OwpenGram', 'FlyGram')])
    edit(root, 'Telegram/SourceFiles/core/application.cpp',
         [('u"OwpenGram Link"_q', 'u"FlyGram Link"_q')])
    edit(root, 'Telegram/SourceFiles/settings/sections/settings_main.cpp', [
        ('rpl::single(u"OwpenGram"_q)', 'rpl::single(u"FlyGram"_q)'),
        ('https://github.com/owpengram/owpengram-server', url)])
    edit(root, 'lib/xdg/org.owpengram.desktop.desktop', [
        ('Name=OwpenGram', 'Name=FlyGram'), ('Name=Quit OwpenGram', 'Name=Quit FlyGram'),
        ('Comment=New era of messaging', 'Comment=FlyGram 16.0 Lab'),
        (';owpengram;', ';flygram;')])
    linux_metadata(root, edit, url)


def linux_metadata(root, edit, url):
    # Keep the original asset paths for Qt's resource aliases. CMake also
    # expects filenames matching the application's new bundle identifier.
    xdg = root / 'lib/xdg'
    name = 'org.owpengram.desktop'
    for suffix in ('desktop', 'service', 'metainfo.xml'):
        original = xdg / (name + '.' + suffix)
        text = original.read_text().replace(name, 'app.flygram.lab16').replace('OwpenGram', 'FlyGramLab16')
        if suffix == 'metainfo.xml':
            component = ET.fromstring(text)
            component.find('summary').text = 'FlyGram 16.0 desktop client for a local test server'
            desc = component.find('description')
            desc.clear()
            ET.SubElement(desc, 'p').text = 'Use a test number to exchange messages on your FlyGram Lab server.'
            dev = component.find('developer')
            dev.set('id', 'app.flygram')
            for child in list(component):
                if child.tag in ('screenshots', 'url'):
                    component.remove(child)
            ET.SubElement(component, 'url', type='homepage').text = url
            ET.SubElement(component, 'url', type='vcs-browser').text = url
            ET.indent(component)
            text = ET.tostring(component, encoding='unicode') + '\n'
        original.write_text(text)
        (xdg / ('app.flygram.lab16.' + suffix)).write_text(text)
    edit(root, 'Telegram/CMakeLists.txt', [
        ('set(branding_app_name "OwpenGram Desktop")', 'set(branding_app_name "FlyGram Desktop")'),
        ('set(branding_short_app_name "OwpenGram")', 'set(branding_short_app_name "FlyGram")'),
        ('set(branding_company_name "OwpenGram")', 'set(branding_company_name "FlyGram")'),
        ('"OwpengramDesktop"', '"FlyGramLab16"'),
        ('org.owpengram.desktop', 'app.flygram.lab16'),
        ('set(output_name "OwpenGram")', 'set(output_name "FlyGramLab16")')])

"""Prepare isolated, version-locked FlyGram 16 client trees. Python 3.10+."""
from pathlib import Path
import argparse
import ipaddress
import json
import re
import subprocess

ROOT = Path(__file__).resolve().parent
PINS = json.loads((ROOT / 'sources.json').read_text())

def edit(root, name, changes):
    file = root / name
    data = file.read_text()
    for old, new in changes:
        if old not in data:
            raise ValueError(f'{name}: missing expected text {old[:50]}')
        data = data.replace(old, new)
    file.write_text(data)

def web(root):
    if '"layer":233}' not in (root / 'src/lib/mtproto/schema.ts').read_text():
        raise ValueError('Unsupported Web layer')
    for name in ['vite.config.ts', 'src/lib/serviceWorker/push.ts',
                 'src/lib/appManagers/apiUpdatesManager.ts', 'src/lang.ts',
                 'src/config/app.ts', 'public/site.webmanifest', 'public/site_apple.webmanifest',
                 'src/tests/owpengramVersionText.test.ts']:
        edit(root, name, [('OwpenGram Web', 'FlyGram Web')])
    edit(root, 'src/lib/owpengram/identity.ts', [("DEFAULT_PRODUCT_NAME = 'OwpenGram'", "DEFAULT_PRODUCT_NAME = 'FlyGram'")])
    edit(root, 'vite.config.ts', [('FlyGram Web: open messenger for your own server or a public one.', 'FlyGram 16.0 · Web')])
    edit(root, 'src/tests/owpengramBrandText.test.ts', [('OwpenGram', 'FlyGram')])

def native(root, client, host, port, public_key):
    # Pin the operator-supplied public key instead of retrieving it over plain HTTP.
    host = str(ipaddress.IPv4Address(host))
    if not 1 <= port <= 65535:
        raise ValueError('Invalid TCP port')
    if not public_key.startswith(b'-----BEGIN RSA PUBLIC KEY-----'):
        raise ValueError('Expected PKCS#1 RSA public key')
    key = subprocess.run(['openssl', 'rsa', '-RSAPublicKey_in', '-RSAPublicKey_out'],
                         input=public_key, check=True, capture_output=True).stdout.decode().strip()
    literal = json.dumps(key)
    if client == 'android-client':
        f = 'TMessagesProj/src/main/java/org/telegram/owpengram/'
        name = f + 'OwpengramServers.java'
        data = (root/name).read_text()
        left = data.index('static final String OWPENGRAM_RSA_KEY =')
        right = data.index(';', left)
        edit(root, name, [
            (data[left:right], 'static final String OWPENGRAM_RSA_KEY = ' + literal),
            ('DEFAULT_HOST = "57.128.193.50"', f'DEFAULT_HOST = "{host}"'),
            ('DEFAULT_PORT = 2398;', f'DEFAULT_PORT = {port};'),
            ('= "OwpenGram";', '= "FlyGram";'),
            ("OwpenGram's own production server RSA key.", "FlyGram lab server public key."),
            ('This is a test OwpenGram server.', 'FlyGram 16.0'),
            ('s.mainDcId           = 1;', 's.mainDcId           = 2;')])
        edit(root, f+'OwpengramUpdater.java', [('return ApplicationLoader.isStandaloneBuild() && BuildVars.OWPENGRAM_BUILD > 0;', 'return false;')])
        edit(root, 'gradle.properties', [('APP_PACKAGE=com.owpengram.messenger', 'APP_PACKAGE=app.flygram.lab16')])
        from android_brand import apply
        apply(root)
        edit(root, 'TMessagesProj_AppStandalone/build.gradle', [
            ('versionName APP_VERSION_NAME', 'versionName "16.0-lab"')])
        # The upstream debug variant points at a release keystore absent in a fresh clone.
        # Let the Android Gradle plugin generate a local debug key instead.
        edit(root, 'TMessagesProj_AppStandalone/build.gradle', [('''        debug {
            storeFile file("../TMessagesProj/config/release.keystore")
            storePassword RELEASE_STORE_PASSWORD
            keyAlias RELEASE_KEY_ALIAS
            keyPassword RELEASE_KEY_PASSWORD
        }''', '        // Use the Android SDK debug keystore.')])
        for strings in (root/'TMessagesProj/src/main/res').glob('values*/strings.xml'):
            data = strings.read_text()
            branded = re.sub(r'(<string name="AppName(?:Beta)?">)[^<]+', r'\g<1>FlyGram', data)
            if data != branded:
                strings.write_text(branded)
    else:
        f = 'Telegram/SourceFiles/'
        name = f+'owpengram/owpengram_servers.cpp'
        data = (root/name).read_text()
        left = data.index('const auto kOfficialRsaPublicKey = ')
        right = data.index(';', left)
        edit(root, name, [
            (data[left:right], 'const auto kOfficialRsaPublicKey = u'+literal+'_q'),
            ('kOfficialDefaultHost = u"57.128.193.50"', f'kOfficialDefaultHost = u"{host}"'),
            ('kOfficialDefaultPort = 2398;', f'kOfficialDefaultPort = {port};'),
            ('tr::lng_owpengram_server_official_name(tr::now)', 'u"FlyGram"_q'),
            ('tr::lng_owpengram_server_official_description(tr::now)', 'u"FlyGram 16.0"_q'),
            ('result.mainDcId = 1;', 'result.mainDcId = 2;')])
        updater = f + 'owpengram/owpengram_updater.cpp'
        contents = (root / updater).read_text()
        start = contents.index('bool Enabled() {')
        end = contents.index('\n}', start)
        edit(root, updater, [(contents[start:end], 'bool Enabled() {\n\treturn false;')])
        edit(root, f+'core/branding.h', [
            ('"OwpenGram Desktop"', '"FlyGram Desktop"'), ('"OwpenGram"', '"FlyGram"'),
            ('"OwpengramDesktop"', '"FlyGramLab16"'), ('org.owpengram.desktop','app.flygram.lab16')])

def checkout(client, root):
    root.mkdir(parents=True, exist_ok=False)
    url = 'https://github.com/owpengram/owpengram-'+client+'.git'
    def git(*args):
        subprocess.run(['git', *args], cwd=root, check=True)
    git('init', '-q')
    git('remote','add','origin',url)
    git('fetch','--depth=1','origin',PINS[client])
    git('checkout','--detach',PINS[client])
    if client in ('android-client', 'desktop-client'):
        for attempt in range(3):
            try:
                git('submodule','update','--init','--recursive','--depth','1','--jobs','4')
                break
            except subprocess.CalledProcessError:
                if attempt == 2:
                    raise

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('client', choices=PINS)
    ap.add_argument('destination', type=Path)
    ap.add_argument('--ip')
    ap.add_argument('--port', type=int, default=2398)
    ap.add_argument('--key', type=Path)
    args = ap.parse_args()
    if args.client != 'web-client' and not (args.ip and args.key):
        ap.error('Native builds require --ip and --key (public PEM only)')
    checkout(args.client, args.destination)
    if args.client == 'web-client':
        web(args.destination)
    else:
        native(args.destination, args.client, args.ip, args.port, args.key.read_bytes())

"""Local FlyGram artwork and display strings for the Android test client."""
from pathlib import Path
import re
from shutil import copyfile

ASSETS = Path(__file__).resolve().parent


def apply(root, edit, project_url):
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
    java = 'TMessagesProj/src/main/java/org/telegram/'
    edit(root, java + 'owpengram/OwpengramServers.java', [
        ('https://github.com/owpengram/owpengram-server', project_url)])
    edit(root, java + 'ui/SettingsActivity.java', [
        ('R.drawable.github_logo, "OwpenGram"', 'R.drawable.github_logo, "FlyGram"'),
        ('return "OwpenGram " + String.format', 'return "FlyGram " + String.format'),
        ('versionName += BuildVars.OWPENGRAM_BUILD > 0 ? "_O" + BuildVars.owpengramBuildLabel(BuildVars.OWPENGRAM_BUILD) : "_dev";',
         '// The Standalone versionName already identifies the lab build.')])
    edit(root, java + 'ui/ProfileActivity.java', [
        ('"OwpenGram", R.drawable.github_logo', '"FlyGram", R.drawable.github_logo')])
    edit(root, java + 'messenger/MessagesController.java', [
        ('user.first_name = "OwpenGram";', 'user.first_name = "FlyGram";')])

    # Preserve app storage paths, protocol/server IDs, attribution, and URLs.
    protected = re.compile(r'https?://[^\s<>"\\]+|<[^>]+>')
    def display(m):
        tag, body, close = m.groups()
        if any(word in body.lower() for word in ('license', 'copyright', 'open source')):
            return m[0]
        if re.search(r'name="(?:AppName(?:Beta)?|Page1Title)"', tag):
            return tag + 'FlyGram' + close
        if 'name="TelegramFeaturesUrl"' in tag and body == 'https://t.me/OwpenGramTips':
            return tag + project_url + close
        # Translate only the app references in the local sign-in flow.
        login = re.search(r'name="(?:SentAppCode\w*|OtherLoginCode|StartMessaging|Page\d+(?:Title|Message))"', tag)
        def rename(text):
            text = text.replace('OwpenGram', 'FlyGram')
            return re.sub(r'\bTelegram\b', 'FlyGram', text) if login else text
        pieces = []
        start = 0
        for match in protected.finditer(body):
            pieces.extend((rename(body[start:match.start()]), match[0]))
            start = match.end()
        return tag + ''.join(pieces) + rename(body[start:]) + close

    for strings in res.glob('values*/strings.xml'):
        data = strings.read_text()
        branded = re.sub(r'(<string\s[^>]*>)(.*?)(</string>)', display, data, flags=re.S)
        if strings.parent.name in ('values', 'values-ru'):
            text = ('Версия 16.0 для тестового сервера FlyGram. Используйте вымышленный номер.'
                    if strings.parent.name == 'values-ru' else
                    'Version 16.0 for the FlyGram test server. Use a fictional phone number.')
            branded = re.sub(r'(<string name="Page1Message">).*?</string>',
                             lambda m: m[1] + text + '</string>', branded, flags=re.S)
        if data != branded:
            strings.write_text(branded)

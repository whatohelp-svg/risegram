"""Apply Windows-specific resources after prepare.py has prepared the Qt tree."""
import argparse
from pathlib import Path
from shutil import copyfile
from prepare import ROOT, edit
from windows.make_icon import write_icon


def windows_resources(client):
    cmake = (client / 'Telegram/CMakeLists.txt').read_text(encoding='utf-8')
    if 'set(output_name "FlyGramLab16")' not in cmake:
        raise ValueError('Run prepare.py desktop-client first.')
    art = client / 'Telegram/Resources/OwpenGram/art'
    write_icon(ROOT / 'flygram_launcher_art.png', art / 'icon256.ico')
    copyfile(art / 'icon256.ico', art / 'icon256_debug.ico')
    edit(client, 'Telegram/Resources/winrc/Telegram.rc', [
        ('"CompanyName", "OwpenGram"', '"CompanyName", "FlyGram"'),
        ('"FileDescription", "OwpenGram Desktop"', '"FileDescription", "FlyGram Desktop"'),
        ('"ProductName", "OwpenGram Desktop"', '"ProductName", "FlyGram Desktop"')])
    edit(client, 'scripts/build-windows.ps1', [
        ("@('OwpenGram.exe', 'Telegram.exe')", "@('FlyGramLab16.exe')")])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prepared_tree', type=Path)
    windows_resources(parser.parse_args().prepared_tree)

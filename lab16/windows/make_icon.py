"""Create a multiresolution Windows icon from the shared mark."""
from pathlib import Path
import struct

def write_icon(source, target):
    from subprocess import check_output
    from shutil import which
    magick = which('magick') or which('convert')
    sizes = (16, 24, 32, 48, 64, 128, 256)
    entries = []
    payload = bytearray()
    for size in sizes:
        png = check_output([magick, str(source), '-resize', f'{size}x{size}', '-strip', 'PNG32:-'])
        assert struct.unpack('>II', png[16:24]) == (size, size)
        entries.append(struct.pack('<BBBBHHII', size % 256, size % 256, 0, 0, 1, 32,
                                   len(png), 6 + 16 * len(sizes) + len(payload)))
        payload.extend(png)
    target.write_bytes(struct.pack('<HHH', 0, 1, len(entries)) + b''.join(entries) + payload)

if __name__ == '__main__':
    root = Path(__file__).resolve().parent
    write_icon(root.parent / 'flygram_launcher_art.png', root / 'FlyGram.ico')

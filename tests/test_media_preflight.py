import gzip
import hashlib
import io
import os
import tarfile
import tempfile
import unittest
from pathlib import Path

from ops.media_preflight import UnsafeArchive, preflight


class MediaPreflightTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.source = self.root / "source.tar.gz"
        self.target = self.root / "target-blobs"
        self.target.mkdir()

    @staticmethod
    def member(name, data=b"", kind=tarfile.REGTYPE, linkname=""):
        meta = tarfile.TarInfo(name)
        meta.type = kind
        meta.linkname = linkname
        meta.size = len(data)
        return meta, io.BytesIO(data)

    def make_archive(self, *entries):
        with tarfile.open(self.source, "w:gz") as archive:
            for meta, data in entries:
                archive.addfile(meta, data)
        return hashlib.sha256(self.source.read_bytes()).hexdigest()

    def test_source_and_compare(self):
        digest = self.make_archive(
            self.member("./blobs", kind=tarfile.DIRTYPE),
            self.member("./blobs/sub", kind=tarfile.DIRTYPE),
            self.member("./blobs/sub/known", b"known"),
            self.member("./blobs/sub/new", b"new"),
            self.member("./blobs/sub/changed", b"aaaaa"),
        )
        subdir = self.target / "sub"
        subdir.mkdir()
        (subdir / "known").write_bytes(b"known")
        (subdir / "changed").write_bytes(b"bbbbb")
        counts = preflight(self.source, digest, self.target)
        self.assertEqual(dict(counts), dict(entries=5, bytes=13, blobs=3, identical=1, missing=1, conflict=1))
        self.assertEqual((subdir / "changed").read_bytes(), b"bbbbb")
        self.assertFalse((subdir / "new").exists())

    def test_reject_unsafe_entries_and_duplicates(self):
        unsafe = [
            self.member("blobs/../escaped", b"x"),
            self.member("/blobs/path", b"x"),
            self.member("blobs/sub\\escaped", b"x"),
            self.member("blobs/_tmp/still-in-progress", b"x"),
            self.member("blobs/link", kind=tarfile.SYMTYPE, linkname="../outside"),
            self.member("blobs/link", kind=tarfile.LNKTYPE, linkname="blobs/ok"),
            self.member("blobs/device", kind=tarfile.CHRTYPE),
        ]
        for entry in unsafe:
            with self.subTest(entry=entry[0].name, kind=entry[0].type):
                digest = self.make_archive(self.member("blobs/ok", b"1"), entry)
                with self.assertRaises(UnsafeArchive):
                    preflight(self.source, digest)
        for entries in [
            [self.member("blobs/name", b"1"), self.member("./blobs/name", b"2")],
            [self.member("blobs/sub/name", b"1"), self.member("./blobs/sub", b"2")],
            [self.member("blobs/sub", b"1"), self.member("./blobs/sub/name", b"2")],
        ]:
            with self.assertRaises(UnsafeArchive):
                preflight(self.source, self.make_archive(*entries))

    def test_target_symlinks_and_fifos_are_not_followed(self):
        target = self.root / "outside"
        target.mkdir()
        (target / "real").write_bytes(b"yes")
        (self.target / "sub").symlink_to(target, target_is_directory=True)
        (self.target / "link").symlink_to(target / "real")
        os.mkfifo(self.target / "fifo")
        digest = self.make_archive(
            self.member("blobs/sub/real", b"yes"),
            self.member("blobs/link", b"yes"),
            self.member("blobs/fifo", b"yes"),
        )
        self.assertEqual(preflight(self.source, digest, self.target)["conflict"], 3)

    def test_verify_sha_trailer_and_concatenated_payload(self):
        self.make_archive(self.member("blobs/item", b"hello"))
        with self.assertRaisesRegex(UnsafeArchive, "SHA-256 mismatch"):
            preflight(self.source, "0" * 64)
        data = self.source.read_bytes()
        self.source.write_bytes(data[:-3])
        with self.assertRaises((EOFError, OSError)):
            preflight(self.source, hashlib.sha256(self.source.read_bytes()).hexdigest())
        self.source.write_bytes(data + gzip.compress(b"second gzip payload"))
        with self.assertRaisesRegex(UnsafeArchive, "after tar end markers"):
            preflight(self.source, hashlib.sha256(self.source.read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()

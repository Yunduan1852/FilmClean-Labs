# SPDX-License-Identifier: Apache-2.0
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from filmclean_labs import cv2audit


class Cv2AuditTest(TestCase):
    def test_clean_directory_passes(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "cv2").mkdir()
            (root / "cv2" / "module.so").write_bytes(b"not a gpl build")
            cv2audit.assert_no_ffmpeg(root / "cv2")

    def test_ffmpeg_library_fails(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "cv2").mkdir()
            (root / "cv2" / "libavcodec.60.dylib").write_bytes(b"")
            with self.assertRaisesRegex(RuntimeError, "FFmpeg libraries"):
                cv2audit.assert_no_ffmpeg(root / "cv2")

    def test_gpl_marker_fails(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "cv2").mkdir()
            (root / "cv2" / "binary.so").write_bytes(b"prefix --enable-gpl suffix")
            with self.assertRaisesRegex(RuntimeError, "GPL FFmpeg marker"):
                cv2audit.assert_no_ffmpeg(root / "cv2")

    def test_overlay_replaces_cv2(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            app = root / "App.app"
            resources = app / "Contents/Resources"
            (resources / "cv2").mkdir(parents=True)
            (resources / "cv2" / "old.bin").write_bytes(b"old")
            clean = root / "clean-cv2"
            clean.mkdir()
            (clean / "new.bin").write_bytes(b"new")
            target = cv2audit.overlay_clean_cv2(app, clean)
            self.assertEqual(target, resources / "cv2")
            self.assertFalse((target / "old.bin").exists())
            self.assertEqual((target / "new.bin").read_bytes(), b"new")

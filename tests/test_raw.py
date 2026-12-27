# SPDX-License-Identifier: Apache-2.0
from pathlib import Path
from subprocess import run
from sys import platform
from unittest import TestCase, skipUnless

from filmclean_labs import raw

ROOT = Path(__file__).resolve().parents[1]


@skipUnless(platform == "darwin", "Core Image bridge is macOS-only")
class RawBridgeTest(TestCase):
    @classmethod
    def setUpClass(cls):
        output = ROOT / "native" / "build" / "libFCRaw.dylib"
        run(["bash", str(ROOT / "native" / "build_rawbridge.sh"), str(output)], check=True)
        raw.bridge.cache_clear()
        cls.library = str(output)

    def test_bridge_loads_and_has_romm_profile(self):
        lib = raw.bridge(self.library)
        self.assertIsNotNone(lib)
        profile = raw.romm_profile()
        self.assertEqual(profile[16:20], b"RGB ")

    def test_extension_check(self):
        self.assertTrue(raw.is_raw("frame.ARW"))
        self.assertFalse(raw.is_raw("frame.tif"))

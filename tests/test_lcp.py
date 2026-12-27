# SPDX-License-Identifier: Apache-2.0
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np

from filmclean_labs import lcp


class LcpTest(TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        profile = self.root / "1.0" / "Example" / "test.lcp"
        profile.parent.mkdir(parents=True)
        row = """<rdf:Description stCamera:Make="Camera" stCamera:CameraRawProfile="True"
        stCamera:Lens="Lens 105" stCamera:LensPrettyName="Example 105" stCamera:FocalLength="105"
        stCamera:SensorFormatFactor="1" stCamera:ApertureValue="6" stCamera:FocusDistance="{}">
        <stCamera:PerspectiveModel stCamera:RadialDistortParam1="0.45">
        <stCamera:VignetteModel stCamera:VignetteModelParam1="-3"/>
        </stCamera:PerspectiveModel></rdf:Description>"""
        profile.write_text(
            '<rdf:RDF xmlns:rdf="urn:test:rdf" xmlns:stCamera="urn:test:camera">'
            + "".join(row.format(distance) for distance in (0.3, 0.5, 10000))
            + "</rdf:RDF>",
            encoding="utf-8",
        )
        self.profile = profile
        self.meta = {
            "make": "CAMERA",
            "lens": "Lens 105",
            "focal": 105,
            "equiv": 105,
            "aperture": 8,
            "native": True,
            "supported": True,
        }
        lcp.clear_cache()
        self.addCleanup(lcp.clear_cache)

    def test_match_and_manual_selection(self):
        with patch.object(lcp, "roots", return_value=[self.root]):
            lcp.clear_cache()
            self.assertIsNone(lcp.match(dict(self.meta, make="unknown")))
            self.assertIsNone(lcp.match(dict(self.meta, equiv=158)))
            self.assertIsNone(lcp.match(dict(self.meta, lens="similar")))
            self.assertEqual(lcp.match(dict(self.meta, distance=0.31)).distance, 0.3)
            manual = lcp.match(self.meta, "near", str(self.profile), 85, 0)
            self.assertIsNotNone(manual)
            self.assertEqual(manual.distance, 0.3)
            self.assertEqual(manual.distortion, 85)
            self.assertEqual(manual.vignette, 0)

    def test_estimated_focus_and_geometry(self):
        with patch.object(lcp, "roots", return_value=[self.root]):
            lcp.clear_cache()
            model = lcp.match(self.meta)
            self.assertTrue(model.estimated)
            self.assertEqual(model.distance, 0.5)
            self.assertIsNotNone(lcp.scale_for(model, 600, 400))
            rgb = np.full((400, 600, 3), 27000, np.uint16)
            original = rgb.copy()
            result = lcp.apply(rgb, model)
            self.assertEqual(result.dtype, rgb.dtype)
            self.assertGreater(result[0, 0, 0], result[200, 300, 0])
            self.assertTrue(np.array_equal(rgb, original))

    def test_independent_controls(self):
        with patch.object(lcp, "roots", return_value=[self.root]):
            lcp.clear_cache()
            model = lcp.match(self.meta)
            grid = np.random.default_rng(7).integers(0, 50000, (200, 300, 3), dtype=np.uint16)
            self.assertFalse(np.array_equal(grid, lcp.apply(grid, model)))
            untouched = lcp.match(self.meta, distortion=0, vignette=0)
            self.assertTrue(np.array_equal(grid, lcp.apply(grid, untouched)))

    def test_gain_is_linear_light(self):
        rng = np.random.default_rng(33)
        rgb = rng.integers(0, 65536, (125, 453, 3), dtype=np.uint16)
        gain = rng.uniform(1, 4, rgb.shape[:2]).astype(np.float32)
        expected = rgb.copy()
        lcp.apply_gain(rgb, gain)
        decode, encode = lcp.curves()
        linear = decode[expected]
        linear *= gain[:, :, None]
        expected = encode[np.minimum(np.rint(linear * 65535), 65535).astype(np.uint16)]
        self.assertTrue(np.array_equal(rgb, expected))

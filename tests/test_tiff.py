# SPDX-License-Identifier: Apache-2.0
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import numpy as np
from PIL import Image

from filmclean_labs import tiff


class TiffTest(TestCase):
    def roundtrip(self, compression):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source.tif"
            output = root / "output.tif"
            original = np.zeros((24, 32, 3), dtype=np.uint8)
            original[:, :, 0] = np.arange(32, dtype=np.uint8)
            original[:, :, 1] = np.arange(24, dtype=np.uint8)[:, None]
            Image.fromarray(original).save(source, format="TIFF", compression=compression)
            edited = original.copy()
            edited[0, :, 2] = 255
            edited[1, :, 2] = 255
            mask = np.zeros(original.shape[0], dtype=bool)
            mask[0] = True
            with output.open("wb") as stream:
                tiff.write8(stream, source, edited, mask)
            tiff.verify(source, output)
            with Image.open(output) as result:
                actual = np.asarray(result)
            self.assertTrue(np.array_equal(actual, edited))

    def test_uncompressed_roundtrip(self):
        self.roundtrip("raw")

    def test_lzw_roundtrip(self):
        self.roundtrip("tiff_lzw")

    def test_rejects_missing_source(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaises(FileNotFoundError):
                with (root / "out.tif").open("wb") as stream:
                    tiff.write8(stream, root / "missing.tif", np.zeros((4, 4), np.uint8), np.ones(4, bool))

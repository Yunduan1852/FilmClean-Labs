# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Yunduan1852
"""Read and apply Adobe Camera Raw LCP profiles without modifying them.

NumPy is enough for matching and the geometry calculations.  Applying a
distortion correction additionally needs OpenCV (``cv2``).

Extra profile roots can be supplied with the ``FILMCLEAN_LCP_DIRS``
environment variable (``os.pathsep``-separated).  Standard Adobe Camera Raw,
Lightroom Classic and platform application-data locations are searched too.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import math
import os
import re
import xml.etree.ElementTree as ET

import numpy as np

AUTO, SYSTEM, OFF, MANUAL = range(4)
DEFAULT = (AUTO, "auto", None, 100, 100)
DISTANCES = ("auto", "near", "far")


def normalize(text):
    return " ".join(str(text).casefold().split())


def roots():
    configured = os.environ.get("FILMCLEAN_LCP_DIRS", "")
    for item in configured.split(os.pathsep):
        if item.strip():
            yield Path(item).expanduser()
    if os.name == "nt":
        for key in ("APPDATA", "PROGRAMDATA"):
            if key in os.environ:
                yield Path(os.environ[key]) / "Adobe/CameraRaw/LensProfiles"
    else:
        for base in (Path.home() / "Library", "/Library"):
            yield Path(base) / "Application Support/Adobe/CameraRaw/LensProfiles"
        yield from Path("/Applications").glob(
            "Adobe Lightroom Classic*/Adobe Lightroom Classic*.app/Contents/Resources/LensProfiles"
        )


@lru_cache(1)
def library():
    profiles = {}
    filenames = set()
    for root in roots():
        for path in sorted(root.rglob("*.[lL][cC][pP]")):
            if path.name.startswith("._"):
                continue
            if path.name in filenames:
                continue
            try:
                with path.open("rb") as stream:
                    head = stream.read(8192).decode("utf-8", "replace")
            except OSError:
                continue
            filenames.add(path.name)
            first = head.split("<stCamera:PerspectiveModel")[0].split(
                "<stCamera:FisheyeModel"
            )[0]
            data = dict(re.findall(r'stCamera:(\w+)="([^"]*)"', first))
            data.update(re.findall(r"<stCamera:(\w+)>([^<]+)</stCamera:", first))
            if normalize(data.get("CameraRawProfile")) != "true":
                continue
            if "<stCamera:PerspectiveModel" not in head:
                continue
            if normalize(data.get("PreferMetadataDistort")) == "true":
                continue
            parts = path.relative_to(root).parts
            brand = (
                parts[1]
                if len(parts) > 2 and parts[0] == "1.0"
                else parts[0]
                if len(parts) > 1
                else "custom"
            )
            profiles[path] = (brand, data)
    return profiles


@lru_cache(1)
def index():
    lookup = {}
    for path, (_, data) in library().items():
        for model in {normalize(data.get(n, "")) for n in ("Lens", "LensPrettyName")}:
            if model and model not in ("unknown", "n/a", "-"):
                key = normalize(data.get("Make", "")), model
                lookup.setdefault(key, []).append(
                    (normalize(data.get("Model", "")), path)
                )
    return lookup


def attrs(node):
    fields = {}
    for element in [node, *[child for child in node if child.tag.endswith("}Description")]]:
        fields.update((k.split("}")[-1], v) for k, v in element.attrib.items())
        fields.update(
            (child.tag.split("}")[-1], child.text.strip())
            for child in element
            if child.text and child.text.strip() and not len(child)
        )
    return fields


def number(value, default=0):
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        return default
    return result if math.isfinite(result) else default


def coefficients(fields, prefix):
    return tuple(number(fields.get(prefix + str(i))) for i in (1, 2, 3))


@lru_cache(64)
def samples(path):
    if path.stat().st_size > 16 * 1024 * 1024:
        return []
    tree = ET.parse(path)
    rows = []
    for entry in tree.iter():
        pm = entry.find("{*}PerspectiveModel")
        if pm is None:
            continue
        info = attrs(entry)
        if normalize(info.get("CameraRawProfile")) != "true":
            continue
        if normalize(info.get("PreferMetadataDistort")) == "true":
            continue
        focal = number(info.get("FocalLength"))
        if focal <= 0:
            continue
        geo = attrs(pm)
        if any(number(geo.get("TangentialDistortParam" + i)) for i in "12"):
            continue
        k = coefficients(geo, "RadialDistortParam")
        vignette = pm.find(".//{*}VignetteModel")
        v = (
            coefficients(attrs(vignette), "VignetteModelParam")
            if vignette is not None
            else (0, 0, 0)
        )
        if not any(k) and not any(v):
            continue
        rows.append((info, geo, k, v))
    return rows


@dataclass(frozen=True)
class Model:
    path: Path
    name: str
    focal: float
    distance: float
    estimated: bool
    fx: float
    fy: float
    cx: float
    cy: float
    k: tuple
    v: tuple
    distortion: int = 100
    vignette: int = 100


def match(meta, distance="auto", manual=None, distortion=100, vignette=100):
    lens = normalize(meta.get("lens", ""))
    make = normalize(meta.get("make", ""))
    focal = number(meta.get("focal"))
    if not manual and (not make or not lens or focal <= 0):
        return None
    found = index().get((make, lens), [])
    if not found and not manual:
        return None
    body = normalize(meta.get("body", ""))
    specific = [p for m, p in found if body and body == m]
    paths = specific or [p for m, p in found if not m] or [p for m, p in found]
    if manual:
        path = Path(manual)
        if path not in library():
            return None
    else:
        if len(paths) != 1:
            return None
        path = paths[0]
    aperture = number(meta.get("aperture"))
    av = 2 * math.log2(aperture) if aperture > 0 else None
    equiv = number(meta.get("equiv"))
    factor = equiv / focal if focal > 0 else 0
    rows = []
    for info, geo, k, v in samples(path):
        if not manual and (
            make != normalize(info.get("Make"))
            or lens not in [normalize(info.get(n)) for n in ("Lens", "LensPrettyName")]
        ):
            continue
        f = number(info.get("FocalLength"))
        sensor = number(info.get("SensorFormatFactor"), 1)
        if not 0.2 < sensor < 15:
            continue
        if not manual and factor > 0 and abs(factor / sensor - 1) > 0.07:
            continue
        if not manual and not factor and body != normalize(info.get("Model")):
            continue
        # Skip zoom settings too far from the actual focal length.
        if not manual and abs(f / focal - 1) > 0.12:
            continue
        stop = number(info.get("ApertureValue"), -1)
        dist = number(info.get("FocusDistance"))
        stop_error = abs(av - stop) if av is not None and stop >= 0 else 100
        rows.append(
            ((abs(f / (focal or f) - 1), stop_error), dist, info, geo, k, v, sensor)
        )
    if not rows:
        return None
    best = min(row[0] for row in rows)
    rows = sorted((row for row in rows if row[0] == best), key=lambda row: row[1])
    measured = number(meta.get("distance"))
    missing = not 0 < measured < 1e6
    if isinstance(distance, float):
        row = min(rows, key=lambda row: abs(row[1] - distance))
    elif distance == "near":
        row = rows[0]
    elif distance == "far":
        row = rows[-1]
    elif missing:
        row = rows[(len(rows) - 1) // 2]
    else:
        row = min(rows, key=lambda row: abs(math.log(max(row[1], 0.001) / measured)))
    _, dist, info, geo, k, v, sensor = row
    if best[1] > 1.1:
        v = (0, 0, 0)
    if not any(k) and not any(v):
        return None
    f = number(info.get("FocalLength"))
    fx = number(geo.get("FocalLengthX"), f * sensor / 36.0)
    fy = number(geo.get("FocalLengthY"), fx)
    cx = number(geo.get("ImageXCenter"), 0.5)
    cy = number(geo.get("ImageYCenter"), 0.5)
    orientation = int(number(meta.get("orientation"), 1))
    if orientation in (2, 3, 7, 8):
        cx = 1 - cx
    if orientation in (3, 4, 6, 7):
        cy = 1 - cy
    if orientation >= 5:
        cx, cy, fx, fy = cy, cx, fy, fx
    if not (0.05 < fx < 100 and 0.05 < fy < 100 and 0.3 < cx < 0.7 and 0.3 < cy < 0.7):
        return None
    return Model(
        path,
        info.get("LensPrettyName", lens),
        f,
        dist,
        missing and distance == "auto" and len(rows) > 1,
        fx,
        fy,
        cx,
        cy,
        k,
        v,
        distortion,
        vignette,
    )


def polynomial(coefficients_, t):
    return 1 + t * (coefficients_[0] + t * (coefficients_[1] + t * coefficients_[2]))


def scale_for(model, width, height):
    side = max(width, height)
    x = max(model.cx, 1 - model.cx) * width / (model.fx * side)
    y = max(model.cy, 1 - model.cy) * height / (model.fy * side)
    r2 = np.linspace(0, x * x + y * y, 512)
    k = tuple(c * model.distortion / 100 for c in model.k)
    radial = polynomial(k, r2)
    deriv = polynomial((3 * k[0], 5 * k[1], 7 * k[2]), r2)
    if not (np.all(deriv > 0.1) and radial.min() > 0.65 and radial.max() < 1.35):
        return None
    # Smallest centered zoom keeping the corrected frame free of empty edges.
    high = max(1.0, float(radial.max()))
    low = 1.0
    for _ in range(14):
        z = (low + high) * 0.5
        if polynomial(k, r2 / (z * z)).max() > z:
            low = z
        else:
            high = z
    return high


@lru_cache(1)
def curves():
    a = np.arange(65536, dtype=np.float32) / 65535
    decode = np.where(a < 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
    encode = np.rint(
        np.where(a <= 0.0031308, a * 12.92, 1.055 * a ** (1 / 2.4) - 0.055) * 65535
    ).astype("uint16")
    return decode, encode


def apply_gain(block, gain):
    """Apply a linear-light gain map to an RGB float32 or uint16 block in place."""
    if block.dtype == np.float32:
        block *= gain[:, :, None]
        return
    if block.dtype != np.uint16:
        raise TypeError("apply_gain expects float32 or uint16 RGB data")
    decode, encode = curves()
    linear = decode[block]
    linear *= gain[:, :, None]
    block[:] = encode[
        np.minimum(np.rint(linear * 65535), 65535).astype(np.uint16)
    ]


def apply(rgb, model):
    """Return an LCP-corrected copy of an RGB uint16 array."""
    import cv2

    height, width = rgb.shape[:2]
    z = scale_for(model, width, height)
    if z is None:
        raise ValueError("lens parameters outside the safe range")
    cx, cy = model.cx * (width - 1), model.cy * (height - 1)
    side = max(width, height)
    out = np.empty_like(rgb)
    x = (np.arange(width, dtype=np.float32)[None, :] - cx) / z
    x2 = (x / (model.fx * side)) ** 2
    for start in range(0, height, 192):
        end = min(height, start + 192)
        y = (np.arange(start, end, dtype=np.float32)[:, None] - cy) / z
        r2 = x2 + (y / (model.fy * side)) ** 2
        scale = polynomial(
            tuple(c * model.distortion / 100 for c in model.k), r2
        )
        block = out[start:end]
        if model.distortion and any(model.k):
            cv2.remap(
                rgb,
                cx + x * scale,
                cy + y * scale,
                cv2.INTER_CUBIC,
                dst=block,
                borderMode=cv2.BORDER_REPLICATE,
            )
        else:
            block[:] = rgb[start:end]
        if model.vignette and any(model.v):
            # Vignetting is a linear-light attenuation at the source radius.
            loss = np.clip(polynomial(model.v, r2 * scale * scale), 0.25, 1.0)
            gain = 1 + (1 / loss - 1) * (model.vignette / 100)
            if block.dtype == np.float32:
                block *= gain[:, :, None]
            else:
                apply_gain(block, gain)
    return out


def clear_cache():
    """Clear profile and lookup caches, for example after changing profile roots."""
    library.cache_clear()
    index.cache_clear()
    samples.cache_clear()
    curves.cache_clear()

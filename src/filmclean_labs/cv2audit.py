# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Yunduan1852
"""Audit OpenCV builds for FFmpeg/GPL components and overlay a clean build.

macOS PyPI OpenCV wheels can contain FFmpeg built with ``--enable-gpl``.
This helper finds FFmpeg libraries and GPL markers in a cv2 package or a
staged macOS app, and can replace a staged app's cv2 package with a build
created by ``tools/build_opencv_macos_noffmpeg.sh``.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys

FFMPEG_LIBRARY_PREFIXES = (
    "libavcodec",
    "libavdevice",
    "libavfilter",
    "libavformat",
    "libavutil",
    "libpostproc",
    "libswresample",
    "libswscale",
    "opencv_videoio_ffmpeg",
)
GPL_MARKERS = (b"--enable-gpl", b"GPL version 3 or later")


def ffmpeg_named_files(root):
    root = Path(root)
    return sorted(
        path
        for path in root.rglob("*")
        if path.is_file() and path.name.startswith(FFMPEG_LIBRARY_PREFIXES)
    )


def binary_files(root):
    root = Path(root)
    for path in root.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        if path.suffix.lower() in (".so", ".dylib", ".dll"):
            yield path


def assert_no_ffmpeg(cv2_dir, app=None):
    """Raise ``RuntimeError`` if FFmpeg libraries or GPL markers are present."""
    cv2_dir = Path(cv2_dir)
    if not cv2_dir.is_dir():
        raise RuntimeError(f"missing cv2 package: {cv2_dir}")
    bad = ffmpeg_named_files(cv2_dir)
    if bad:
        raise RuntimeError(
            "FFmpeg libraries still present in cv2: "
            + ", ".join(str(path) for path in bad[:8])
        )
    markers = []
    for path in binary_files(cv2_dir):
        data = path.read_bytes()
        for marker in GPL_MARKERS:
            if marker in data:
                markers.append((path, marker.decode("ascii")))
    if markers:
        detail = ", ".join(f"{path.name}: {marker}" for path, marker in markers[:8])
        raise RuntimeError("GPL FFmpeg marker found in cv2 binaries: " + detail)
    if app is not None:
        app = Path(app)
        bad = ffmpeg_named_files(app)
        if bad:
            raise RuntimeError(
                "FFmpeg libraries still present in app: "
                + ", ".join(str(path) for path in bad[:8])
            )


def overlay_clean_cv2(app, clean_cv2):
    """Replace cv2 in a staged macOS app copy, then audit the result."""
    app = Path(app)
    resources = app / "Contents/Resources"
    clean_cv2 = Path(clean_cv2)
    if not resources.is_dir():
        raise RuntimeError(f"not a macOS app bundle: {app}")
    if not clean_cv2.is_dir():
        raise RuntimeError(f"missing clean OpenCV package: {clean_cv2}")
    target = resources / "cv2"
    if target.resolve() == clean_cv2.resolve():
        raise RuntimeError("clean cv2 source and app target must differ")
    if target.exists() or target.is_symlink():
        if target.is_symlink() or target.is_file():
            target.unlink()
        else:
            shutil.rmtree(target)
    shutil.copytree(clean_cv2, target, symlinks=False)
    assert_no_ffmpeg(target, app=app)
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    check = subparsers.add_parser("check", help="audit a cv2 directory or app")
    check.add_argument("--cv2", required=True, type=Path)
    check.add_argument("--app", type=Path)
    overlay = subparsers.add_parser("overlay", help="replace cv2 in a staged app")
    overlay.add_argument("--app", required=True, type=Path)
    overlay.add_argument("--cv2", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            assert_no_ffmpeg(args.cv2, app=args.app)
            print("OK: no FFmpeg libraries or GPL markers found")
        else:
            target = overlay_clean_cv2(args.app, args.cv2)
            print(f"OK: overlaid {target}")
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

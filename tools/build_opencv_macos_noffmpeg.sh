#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Yunduan1852
#
# Rebuild a macOS arm64 OpenCV package without FFmpeg.
#
# PyPI OpenCV wheels for macOS can bundle FFmpeg built with --enable-gpl.
# This script downloads a pinned OpenCV source release and builds only the
# modules needed by numpy-in/numpy-out image tools (core, imgproc, photo,
# objdetect, dnn, python3), with videoio/highgui and FFmpeg disabled.
#
# Usage:
#   FC_PYTHON=/path/to/python3.14 bash tools/build_opencv_macos_noffmpeg.sh
#   FC_OPENCV_OUT=/path/to/out bash tools/build_opencv_macos_noffmpeg.sh
#
# Output defaults to vendor/opencv-5.0.0-macos-arm64-noffmpeg/.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="5.0.0"
ARCH="$(uname -m)"
PY="${FC_PYTHON:-python3.14}"
WORK="${FC_OPENCV_WORK:-${TMPDIR:-/tmp}/filmclean-labs-opencv-${VERSION}-build}"
OUT="${FC_OPENCV_OUT:-$ROOT/vendor/opencv-${VERSION}-macos-arm64-noffmpeg}"
URL="https://github.com/opencv/opencv/archive/refs/tags/${VERSION}.tar.gz"
SOURCE_SHA256="b0528f5a1d379d59d4701cb28c36e22214cc51cf64594e5b56f2d3e6c0233095"
JOBS="${FC_BUILD_JOBS:-8}"

if [[ "$(uname -s)" != "Darwin" || "$ARCH" != "arm64" ]]; then
    echo "This script must run on an arm64 Mac." >&2
    exit 1
fi
if ! command -v "$PY" >/dev/null 2>&1; then
    echo "Python not found: $PY (set FC_PYTHON)." >&2
    exit 1
fi

mkdir -p "$WORK"
TARBALL="$WORK/opencv-${VERSION}.tar.gz"
if [[ ! -f "$TARBALL" ]]; then
    echo "Downloading OpenCV ${VERSION} source..."
    curl -fL --retry 3 -o "$TARBALL.part" "$URL"
    mv "$TARBALL.part" "$TARBALL"
fi
ACTUAL_SHA="$(shasum -a 256 "$TARBALL" | awk '{print $1}')"
if [[ "$ACTUAL_SHA" != "$SOURCE_SHA256" ]]; then
    echo "OpenCV source SHA-256 mismatch: $ACTUAL_SHA" >&2
    exit 1
fi

if [[ ! -x "$WORK/venv/bin/cmake" ]]; then
    echo "Creating build venv with cmake, ninja and numpy..."
    "$PY" -m venv "$WORK/venv"
    "$WORK/venv/bin/pip" install -q --upgrade pip
    "$WORK/venv/bin/pip" install -q cmake ninja numpy
fi
export PATH="$WORK/venv/bin:$PATH"

rm -rf "$WORK/src" "$WORK/build" "$WORK/install"
mkdir -p "$WORK/src"
echo "Extracting source..."
tar -xzf "$TARBALL" -C "$WORK/src" --strip-components=1

echo "Configuring OpenCV ${VERSION} (FFmpeg OFF)..."
cmake -S "$WORK/src" -B "$WORK/build" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_OSX_ARCHITECTURES=arm64 \
  -DCMAKE_OSX_DEPLOYMENT_TARGET=15.0 \
  -DCMAKE_INSTALL_PREFIX="$WORK/install" \
  -DBUILD_LIST=core,imgproc,photo,objdetect,dnn,python3 \
  -DBUILD_opencv_python3=ON \
  -DBUILD_opencv_python_bindings_generator=ON \
  -DBUILD_SHARED_LIBS=OFF \
  -DBUILD_TESTS=OFF -DBUILD_PERF_TESTS=OFF -DBUILD_EXAMPLES=OFF -DBUILD_DOCS=OFF \
  -DBUILD_opencv_apps=OFF \
  -DWITH_FFMPEG=OFF -DWITH_GSTREAMER=OFF -DWITH_AVFOUNDATION=OFF \
  -DWITH_OPENCL=OFF -DWITH_OPENCLAMDBLAS=OFF -DWITH_OPENCLAMDFFT=OFF -DWITH_METAL=OFF \
  -DWITH_IPP=OFF -DWITH_ITT=OFF -DWITH_EIGEN=OFF -DWITH_CUDA=OFF -DWITH_QUIRC=OFF \
  -DWITH_OPENEXR=OFF -DWITH_WEBP=OFF -DWITH_OPENJPEG=OFF -DWITH_JASPER=OFF \
  -DBUILD_opencv_java=OFF -DBUILD_opencv_js=OFF -DBUILD_opencv_objc=OFF \
  -DENABLE_PRECOMPILED_HEADERS=OFF \
  -DOPENCV_ENABLE_NONFREE=OFF \
  -DPYTHON3_EXECUTABLE="$WORK/venv/bin/python" \
  -DPYTHON3_NUMPY_INCLUDE_DIRS="$("$WORK/venv/bin/python" -c 'import numpy; print(numpy.get_include())')" \
  > "$WORK/configure.log" 2>&1

if grep -q "To be built:.*videoio" "$WORK/configure.log" || \
   grep -q "To be built:.*highgui" "$WORK/configure.log"; then
    echo "Unexpected video/GUI OpenCV module in build list." >&2
    exit 1
fi

echo "Building OpenCV (${JOBS} jobs)..."
cmake --build "$WORK/build" --parallel "$JOBS" > "$WORK/build.log" 2>&1
echo "Installing OpenCV..."
cmake --install "$WORK/build" > "$WORK/install.log" 2>&1

CVDIR="$(find "$WORK/install" -type d -name cv2 -print -quit)"
if [[ -z "$CVDIR" ]]; then
    echo "Installed cv2 package not found." >&2
    exit 1
fi
rm -rf "$OUT"
mkdir -p "$OUT"
cp -R "$CVDIR" "$OUT/cv2"
cp "$WORK/src/LICENSE" "$OUT/cv2/LICENSE-OpenCV.txt"

if find "$OUT/cv2" -type f \( -name 'libavcodec*' -o -name 'libavformat*' \
    -o -name 'libavutil*' -o -name 'libavdevice*' -o -name 'libavfilter*' \
    -o -name 'libpostproc*' -o -name 'libswresample*' -o -name 'libswscale*' \
    -o -name 'opencv_videoio_ffmpeg*' \) | grep -q .; then
    echo "FFmpeg library unexpectedly present in clean cv2." >&2
    exit 1
fi
if grep -rIl --include='*.so' --include='*.dylib' -e '--enable-gpl' \
    -e 'GPL version 3 or later' "$OUT/cv2" | grep -q .; then
    echo "GPL FFmpeg marker unexpectedly present in clean cv2." >&2
    exit 1
fi

PYTHONPATH="$OUT" "$WORK/venv/bin/python" - <<'PY'
import cv2

info = cv2.getBuildInformation()
print("OpenCV smoke:", cv2.__version__)
assert hasattr(cv2, "FaceDetectorYN"), "FaceDetectorYN missing"
assert hasattr(cv2, "inpaint"), "photo.inpaint missing"
assert not hasattr(cv2, "VideoCapture"), "videoio unexpectedly built"
assert "FFMPEG" not in info.upper() or "FFMPEG: NO" in info.upper(), info
print("OpenCV smoke passed (no FFmpeg/videoio).")
PY

{
    echo "OpenCV version: $VERSION"
    echo "Source SHA-256: $SOURCE_SHA256"
    echo "Built (UTC): $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "Architecture: $ARCH, deployment target 15.0"
    echo "Build list: core imgproc photo objdetect dnn python3 (dependencies: features flann geometry)"
    echo "WITH_FFMPEG=OFF; videoio and highgui not built"
    echo "Build options: BUILD_SHARED_LIBS=OFF WITH_OPENCL=OFF WITH_METAL=OFF WITH_IPP=OFF WITH_OPENEXR=OFF WITH_WEBP=OFF WITH_OPENJPEG=OFF"
    echo "CMake: $(cmake --version | head -1)"
    echo "ninja: $(ninja --version)"
    echo "numpy headers: $("$WORK/venv/bin/python" -c 'import numpy; print(numpy.__version__)')"
    echo "cv2 native SHA-256:"
    find "$OUT/cv2" -type f \( -name '*.so' -o -name '*.dylib' \) -print0 | sort -z | \
        xargs -0 shasum -a 256
} > "$OUT/build-info.txt"

echo "DONE: $OUT"

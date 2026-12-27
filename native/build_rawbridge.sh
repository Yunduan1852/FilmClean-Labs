#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Yunduan1852
# Build the Core Image RAW bridge on macOS. Usage: native/build_rawbridge.sh [output.dylib]
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="${1:-$HERE/build/libFCRaw.dylib}"
if [[ "$(uname -s)" != "Darwin" ]]; then
    echo "This bridge requires macOS." >&2
    exit 1
fi
mkdir -p "$(dirname "$OUT")"
xcrun clang -dynamiclib -O2 -fobjc-arc -mmacosx-version-min=15.0 \
    -framework Foundation -framework CoreGraphics -framework CoreImage -framework ImageIO \
    "$HERE/rawbridge.m" -o "$OUT"
echo "Built $OUT"

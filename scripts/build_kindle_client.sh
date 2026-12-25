#!/usr/bin/env bash
# Cross-compile kindle-client/src/inkycal_push.c into a static ARMv7 softfp
# musl binary compatible with Kindle Paperwhite 1 (EY21, Linux 2.6.31).
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="$ROOT_DIR/kindle-client/bin"
OUT_BIN="$OUT_DIR/inkycal-push"
IMAGE_TAG="inkycal-kindle-builder:arm-musl-v2"

mkdir -p "$OUT_DIR"

if ! command -v docker >/dev/null 2>&1; then
    echo "ERROR: docker is required to cross-compile kindle-client/bin/inkycal-push" >&2
    exit 1
fi

HOST_ARCH="$(uname -m)"
if [ "$HOST_ARCH" = "arm64" ] || [ "$HOST_ARCH" = "aarch64" ]; then
    DOCKER_PLAT="linux/arm64"
    ZIG_ARCH="aarch64"
else
    DOCKER_PLAT="linux/amd64"
    ZIG_ARCH="x86_64"
fi

# Build reusable native-arch cross-compiler image (musl + static zlib for arm-linux-musleabi) once
if ! docker image inspect "$IMAGE_TAG" >/dev/null 2>&1; then
    echo "==> Building reusable ARM musl cross-compiler Docker image ($IMAGE_TAG on $DOCKER_PLAT)..."
    docker build --platform "$DOCKER_PLAT" --build-arg "ZIG_ARCH=$ZIG_ARCH" -t "$IMAGE_TAG" - <<'EOF'
FROM alpine:3.20
ARG ZIG_ARCH=aarch64
RUN apk add --no-cache curl xz build-base
# Install zig (includes built-in arm-linux-musleabi C cross-compiler targeting Linux 2.6.31+)
RUN curl -fsSL "https://ziglang.org/download/0.13.0/zig-linux-${ZIG_ARCH}-0.13.0.tar.xz" \
    | tar -xJ -C /opt \
    && ln -s "/opt/zig-linux-${ZIG_ARCH}-0.13.0/zig" /usr/local/bin/zig
# Build static libz.a for arm-linux-musleabi
RUN curl -fsSL https://github.com/madler/zlib/releases/download/v1.3.1/zlib-1.3.1.tar.gz | tar -xz -C /tmp \
    && cd /tmp/zlib-1.3.1 \
    && CC="zig cc -target arm-linux-musleabi -mcpu=cortex_a8 -Os" \
       AR="zig ar" \
       RANLIB="zig ranlib" \
       ./configure --static --prefix=/opt/arm-sysroot \
    && make -j4 libz.a \
    && make install \
    && rm -rf /tmp/zlib-1.3.1
EOF
fi

echo "==> Cross-compiling inkycal_push.c -> kindle-client/bin/inkycal-push (arm-linux-musleabi static)..."
docker run --rm --platform "$DOCKER_PLAT" \
    -v "$ROOT_DIR/kindle-client:/work" \
    "$IMAGE_TAG" \
    zig cc -target arm-linux-musleabi -mcpu=cortex_a8 -Os -s -static \
    -Wall -Wextra -Werror \
    -I/opt/arm-sysroot/include \
    /work/src/inkycal_push.c \
    /opt/arm-sysroot/lib/libz.a \
    -o /work/bin/inkycal-push

chmod +x "$OUT_BIN"
ls -lh "$OUT_BIN"
file "$OUT_BIN" || true

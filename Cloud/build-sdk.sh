#!/usr/bin/env bash
# Builds the NodeSDK for linux-x64 inside an Ubuntu 16.04 WSL distro (glibc 2.23) and copies the
# output to Cloud/sdk. It mirrors the "build-linux-glibc" job of .github/workflows/publish-sdk.yml
# (same OS image, clang-9 and .NET 8 SDK), so the result matches NodeSDK-Linux-glibc.zip.
#
# Run from Windows, in the Cloud folder:  npm run build:sdk:wsl
#
# One-time setup on an x64 Windows machine (WSL cannot run an x64 distro on ARM64 Windows):
#   curl -LO https://cloud-images.ubuntu.com/releases/xenial/release/ubuntu-16.04-server-cloudimg-amd64-wsl.rootfs.tar.gz
#   wsl --import Ubuntu-16.04 %LOCALAPPDATA%\WSL\Ubuntu-16.04 ubuntu-16.04-server-cloudimg-amd64-wsl.rootfs.tar.gz
# The first run installs clang-9, zlib and the .NET 8 SDK in the distro; later runs reuse them.
set -eu
export DEBIAN_FRONTEND=noninteractive
export DOTNET_CLI_TELEMETRY_OPTOUT=1
export DOTNET_NOLOGO=1
export DOTNET_ROOT=/opt/dotnet
export PATH="/opt/dotnet:$PATH"

REPO="$(cd "$(dirname "$0")/.." && pwd)"
SDK_OUT="$REPO/Cloud/sdk"
PUB=/tmp/xvirus-nodesdk-linux-glibc

if ! command -v clang-9 > /dev/null; then
  echo "=== install build tools ==="
  apt-get update -q
  apt-get install -y curl wget git zip ca-certificates gnupg software-properties-common
  wget -qO - https://apt.llvm.org/llvm-snapshot.gpg.key | apt-key add -
  echo 'deb http://apt.llvm.org/xenial/ llvm-toolchain-xenial-9 main' > /etc/apt/sources.list.d/llvm.list
  apt-get update -q
  apt-get install -y clang-9 zlib1g-dev
  ln -sf /usr/bin/clang-9 /usr/bin/clang
fi

if [ ! -x /opt/dotnet/dotnet ]; then
  echo "=== install .NET 8 SDK ==="
  curl -fsSL https://dot.net/v1/dotnet-install.sh | bash -s -- --channel 8.0 --install-dir /opt/dotnet
fi

echo "=== publish linux-x64 ==="
rm -rf "$PUB"
dotnet publish "$REPO/NodeSDK/NodeSDK.csproj" -c Release -r linux-x64 -o "$PUB"

echo "=== copy outputs to Cloud/sdk ==="
cp -f "$PUB/XvirusNodeSDK.node" "$PUB/XvirusNodeSDK.mjs" "$PUB/import.cjs" "$SDK_OUT/"
# Root .so files: ONNX Runtime, loaded from next to the .node module.
cp -f "$PUB"/*.so "$SDK_OUT/"
# LLamaSharp resolves its llama.cpp backend via the relative path
# runtimes/linux-x64/native/<avx-variant>/libllama.so (plus libggml*/libmtmd
# dependencies from the same tree), searched from the SDK base folder — copy it
# with the directory layout intact or the script AI engine cannot load.
mkdir -p "$SDK_OUT/runtimes"
rm -rf "$SDK_OUT/runtimes/linux-x64"
cp -rf "$PUB/runtimes/linux-x64" "$SDK_OUT/runtimes/"

echo "=== done ==="
head -1 "$SDK_OUT/XvirusNodeSDK.mjs"
ls -la "$SDK_OUT"

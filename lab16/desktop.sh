#!/usr/bin/env bash
# Inside an ephemeral Arch container, mounted at the client source root.
set -euo pipefail
source scripts/lib/build-linux-steps.sh
pacman -Syu --noconfirm --needed --noprogressbar "${PACMAN_PACKAGES[@]}" clang
useradd -m -o -u "$(stat -c %u .)" builder
runuser -u builder -- bash -eu <<'BUILD'
export HOME=/home/builder
export CC=clang CXX=clang++
sed -i -e '/^set(branding_/s/OwpenGram/FlyGram/g' \
    -e 's/"OwpengramDesktop"/"FlyGramLab16"/g' \
    -e 's/org.owpengram.desktop/app.flygram.lab16/g' \
    -e 's/set(output_name "OwpenGram")/set(output_name "FlyGramLab16")/' Telegram/CMakeLists.txt
# Cap compile parallelism for the hosted runner and use lower optimisation for lab builds.
sed -i 's/-j"$(nproc)"/-j3/g; /-DDESKTOP_APP_USE_PACKAGED=ON/a\        "-DCMAKE_CXX_FLAGS_RELEASE=-O1 -DNDEBUG"' scripts/lib/build-linux-steps.sh
bash scripts/build-linux.sh --release --no-monitor
mkdir -p artifact
test -x out/FlyGramLab16
ldd out/FlyGramLab16 >artifact/libraries.txt
if grep -F 'not found' artifact/libraries.txt; then exit 1; fi
pacman -Q >artifact/packages.txt
tar -czf artifact/FlyGram-16-Lab-Linux-x86_64.tar.gz -C out FlyGramLab16
cd artifact
sha256sum *.tar.gz | tee SHA256SUMS
BUILD

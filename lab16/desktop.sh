#!/usr/bin/env bash
# Inside an ephemeral Arch container, mounted at the client source root.
set -euo pipefail
source scripts/lib/build-linux-steps.sh
# tgcalls requires the pre-M159 API in libtg_owt r513, including rtc and cricket.
echo 'Server = https://archive.archlinux.org/repos/2026/12/03/$repo/os/$arch' > /etc/pacman.d/mirrorlist
sed -i 's/^#*ParallelDownloads.*/ParallelDownloads = 10/' /etc/pacman.conf
pacman -Syyuu --noconfirm --needed --noprogressbar "${PACMAN_PACKAGES[@]}" \
    clang rust inetutils fmt libsrtp opus qrcodegencpp-cmake ccache glib2-devel gobject-introspection vulkan-headers boost-libs libfido2 libepoxy libva libvpx ttf-opensans
pacman -Scc --noconfirm
useradd -m -o -u "$(stat -c %u .)" builder
runuser -u builder -- bash -eu <<'BUILD'
export HOME=/home/builder
export CCACHE_DIR="$PWD/.ci-objects" CCACHE_MAXSIZE=2G
export CCACHE_SLOPPINESS=pch_defines,time_macros
export CMAKE_CXX_COMPILER_LAUNCHER=ccache CMAKE_C_COMPILER_LAUNCHER=ccache
export CC=clang CXX=clang++ CARGO_BUILD_JOBS=3 CARGO_PROFILE_RELEASE_OPT_LEVEL=1
# Match snap/snapcraft.yaml for the two Rust libraries sharing one runtime.
prefix="$PWD/.ci-prefix"
export OWPENGRAM_DEPS_PREFIX="$prefix"
if [ ! -f "$prefix/.rust-ready" ]; then
mkdir -p "$prefix/lib" "$prefix/include/tlottie" "$prefix/include/wallet_engine"
fetch_part() {
    local part=$1 url revision
    url=$(awk -v key="$part:" '$1==key {part=1;next} part && $1=="source:" {print $2;exit}' snap/snapcraft.yaml)
    revision=$(awk -v key="$part:" '$1==key {part=1;next} part && $1=="source-commit:" {print $2;exit}' snap/snapcraft.yaml)
    test "${#revision}" = 40
    git init -q "$HOME/$part"
    git -C "$HOME/$part" fetch --depth 1 "$url" "$revision"
    git -C "$HOME/$part" checkout -q --detach "$revision"
}
fetch_part patches
fetch_part tlottie
fetch_part wallet-engine
git -C "$HOME/wallet-engine" apply "$HOME/patches/wallet-engine.patch"
# serde 1.0.229 has been withdrawn from the registry.
sed -i 's/"=1.0.229"/"=1.0.230"/' "$HOME/wallet-engine/Cargo.toml"
(
    cd "$HOME"
    cargo new --lib --vcs none tdesktop_rust
    cd tdesktop_rust
    printf 'pub use ::tlottie;\npub use ::wallet_engine;\n' >src/lib.rs
    cargo add --path ../tlottie --features c-api
    cargo add --path ../wallet-engine
    cargo rustc --lib --release --crate-type staticlib --crate-type cdylib
    objcopy --strip-debug target/release/libtdesktop_rust.a "$prefix/lib/libtdesktop_rust.a"
    cp ../tlottie/include/tlottie.h "$prefix/include/tlottie/"
    cargo run --manifest-path ../wallet-engine/bindgen/cpp/bindgen/Cargo.toml --locked -- \
        --library --out-dir "$prefix/include/wallet_engine" target/release/libtdesktop_rust.so
)
touch "$prefix/.rust-ready"
fi
for file in lib/xdg/org.owpengram.desktop.*; do
    sed 's/org\.owpengram\.desktop/app.flygram.lab16/g;s/OwpenGram/FlyGramLab16/g' "$file" > "lib/xdg/app.flygram.lab16.${file#lib/xdg/org.owpengram.desktop.}"
done
sed -i -e '/^set(branding_/s/OwpenGram/FlyGram/g' \
    -e 's/"OwpengramDesktop"/"FlyGramLab16"/g' \
    -e 's/org.owpengram.desktop/app.flygram.lab16/g' \
    -e 's/set(output_name "OwpenGram")/set(output_name "FlyGramLab16")/' Telegram/CMakeLists.txt
# Cap compile parallelism for the hosted runner and use lower optimisation for lab builds.
sed -i 's/-j"$(nproc)"/-j3/g; /-DDESKTOP_APP_USE_PACKAGED=ON/a\        "-DCMAKE_CXX_FLAGS_RELEASE=-O1 -DNDEBUG"' scripts/lib/build-linux-steps.sh
bash scripts/build-linux.sh --release --no-monitor
mkdir -p artifact
binary=$(find out -type f -name FlyGramLab16 -executable -print -quit)
test -x "$binary"
ldd "$binary" >artifact/libraries.txt
if grep -F 'not found' artifact/libraries.txt; then exit 1; fi
pacman -Q >artifact/packages.txt
tar -czf artifact/FlyGram-16-Lab-Linux-x86_64.tar.gz -C "$(dirname "$binary")" FlyGramLab16
cd artifact
sha256sum *.tar.gz | tee SHA256SUMS
BUILD

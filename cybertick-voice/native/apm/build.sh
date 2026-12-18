#!/usr/bin/env bash
# Builds libcybertick_apm: WebRTC Audio Processing (AEC3 + NS + AGC2 + HPF) + JNI wrapper (apm_jni.cc)
# as ONE self-contained shared library (APM and abseil linked statically, static libc++, only the
# Java_* JNI symbols exported, 16 KB page alignment).
#
# Source:  freedesktop/PulseAudio webrtc-audio-processing v2.1 (BSD-3-Clause, see COPYING in the
#          tarball; WebRTC upstream ~M131) + abseil-cpp 20240722.0 (Apache-2.0) via its meson wrap,
#          whose source/patch hashes are pinned inside the tarball's subprojects/abseil-cpp.wrap.
# Tools:   NDK 28.2.13676358 (API 30), meson + ninja (`uv tool install meson; uv tool install ninja`),
#          JDK 17 (JNI headers for the host build), Xcode clang (host build).
# Outputs: voice/src/main/jniLibs/{arm64-v8a,armeabi-v7a,x86_64}/libcybertick_apm.so
#          voice/native-host/libcybertick_apm.dylib   (macOS arm64, for JVM unit tests)
# Rerun:   native/apm/build.sh            (incremental; `rm -rf native/apm/build` for a clean build)
#          ABIS="arm64-v8a" native/apm/build.sh   to build a subset; HOST=0 skips the dylib.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
B="$HERE/build"
VER=v2.1
SHA256=2358883a8551711f3b6169f6799c003dc1a6efd37bdb24a135a015cc9e3d7713
URL="https://gitlab.freedesktop.org/pulseaudio/webrtc-audio-processing/-/archive/$VER/webrtc-audio-processing-$VER.tar.gz"
API=30
NDK="${ANDROID_NDK_HOME:-$HOME/Library/Android/sdk/ndk/28.2.13676358}"
TC="$NDK/toolchains/llvm/prebuilt/darwin-x86_64"
ABIS="${ABIS-arm64-v8a armeabi-v7a x86_64}"
HOST="${HOST:-1}"
export PATH="$HOME/.local/bin:$PATH"
command -v meson >/dev/null && command -v ninja >/dev/null || { echo "need meson+ninja: uv tool install meson; uv tool install ninja" >&2; exit 1; }

# --- fetch (pinned) ---
mkdir -p "$B/dl"
TGZ="$B/dl/webrtc-audio-processing-$VER.tar.gz"
[ -f "$TGZ" ] || curl -fsSL -o "$TGZ" "$URL"
echo "$SHA256  $TGZ" | shasum -a 256 -c - >/dev/null || { echo "sha256 mismatch for $TGZ" >&2; exit 1; }
SRC="$B/src"
if [ ! -f "$SRC/meson.build" ]; then
  rm -rf "$SRC" && mkdir -p "$SRC"
  tar xzf "$TGZ" -C "$SRC" --strip-components=1
fi
meson subprojects download --sourcedir "$SRC" >/dev/null  # abseil, hash-checked by the wrap

ABSL="$(ls -d "$SRC"/subprojects/abseil-cpp-*/ | head -1)"
INC=(-I"$SRC" -I"$SRC/webrtc" -I"$ABSL")
CXXFLAGS=(-std=c++17 -O2 -fPIC -fvisibility=hidden -ffunction-sections -fdata-sections -DNDEBUG -DWEBRTC_POSIX)
ARGS="['-fPIC', '-fvisibility=hidden', '-ffunction-sections', '-fdata-sections', '-ffile-prefix-map=$SRC=.']"

# meson static build of APM + abseil into $1; extra setup args follow.
meson_build() {
  local dir="$1"; shift
  [ -f "$dir/build.ninja" ] || meson setup "$dir" "$SRC" -Ddefault_library=static -Dbuildtype=release \
    -Db_ndebug=true --wrap-mode=forcefallback -Dc_args="$ARGS" -Dcpp_args="$ARGS" "$@" >/dev/null
  ninja -C "$dir" --quiet
  LIBS=(); while IFS= read -r f; do LIBS+=("$f"); done < <(find "$dir" -name '*.a' | sort)  # path has spaces
}

# --- Android ---
for abi in $ABIS; do
  case $abi in
    arm64-v8a)   triple=aarch64-linux-android;     fam=aarch64; cpu=aarch64; defs=(-DWEBRTC_ARCH_ARM64 -DWEBRTC_HAS_NEON) ;;
    armeabi-v7a) triple=armv7a-linux-androideabi;  fam=arm;     cpu=armv7a;  defs=(-DWEBRTC_ARCH_ARM -DWEBRTC_ARCH_ARM_V7 -DWEBRTC_HAS_NEON -mfpu=neon) ;;
    x86_64)      triple=x86_64-linux-android;      fam=x86_64;  cpu=x86_64;  defs=(-DWEBRTC_ENABLE_AVX2) ;;
    *) echo "unknown ABI $abi" >&2; exit 1 ;;
  esac
  d="$B/$abi"; mkdir -p "$d"
  cat >"$d/cross.ini" <<EOF
[binaries]
c = '$TC/bin/$triple$API-clang'
cpp = '$TC/bin/$triple$API-clang++'
ar = '$TC/bin/llvm-ar'
strip = '$TC/bin/llvm-strip'
[host_machine]
system = 'android'
cpu_family = '$fam'
cpu = '$cpu'
endian = 'little'
EOF
  meson_build "$d/meson" --cross-file "$d/cross.ini"
  out="$ROOT/voice/src/main/jniLibs/$abi/libcybertick_apm.so"; mkdir -p "$(dirname "$out")"
  "$TC/bin/$triple$API-clang++" -shared "${CXXFLAGS[@]}" "${defs[@]}" -DWEBRTC_ANDROID -DWEBRTC_LINUX "${INC[@]}" \
    "$HERE/apm_jni.cc" -Wl,--start-group "${LIBS[@]}" -Wl,--end-group \
    -static-libstdc++ -llog -Wl,--gc-sections -Wl,--version-script="$HERE/exports.map" \
    -Wl,-z,max-page-size=16384 -Wl,-z,noexecstack -Wl,--build-id=sha1 -o "$out"
  "$TC/bin/llvm-strip" --strip-unneeded "$out"
  echo "$abi: $(wc -c <"$out" | tr -d ' ') bytes"
done

# --- host macOS (JVM unit tests) ---
if [ "$HOST" = 1 ]; then
  JAVA_HOME="${JAVA_HOME:-$(brew --prefix openjdk@17)/libexec/openjdk.jdk/Contents/Home}"
  d="$B/host"; meson_build "$d/meson"
  out="$ROOT/voice/native-host/libcybertick_apm.dylib"; mkdir -p "$(dirname "$out")"
  clang++ -dynamiclib "${CXXFLAGS[@]}" -DWEBRTC_MAC -DWEBRTC_ARCH_ARM64 -DWEBRTC_HAS_NEON "${INC[@]}" \
    -I"$JAVA_HOME/include" -I"$JAVA_HOME/include/darwin" "$HERE/apm_jni.cc" "${LIBS[@]}" \
    -framework CoreFoundation -Wl,-dead_strip -Wl,-exported_symbol,'_Java_*' -install_name @rpath/libcybertick_apm.dylib -o "$out"
  strip -x "$out"
  echo "host: $(wc -c <"$out" | tr -d ' ') bytes"
fi

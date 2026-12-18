#!/bin/sh
# Builds libcybertick_mww (microWakeWord: TFLite Micro + micro frontend, pinned in CMakeLists.txt,
# all Apache-2.0 / BSD-3 kissfft) for the Android ABIs into voice/src/main/jniLibs, and for this
# host into voice/native-host (JVM unit tests). Rerun after changing anything in native/mww.
set -eu
cd "$(dirname "$0")"
SDK="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
NDK="$SDK/ndk/28.2.13676358"
CMAKE="$SDK/cmake/3.31.6/bin/cmake"
OUT=../../voice
for ABI in arm64-v8a armeabi-v7a x86_64; do
    "$CMAKE" -S . -B "build/$ABI" -G Ninja -DCMAKE_MAKE_PROGRAM="$SDK/cmake/3.31.6/bin/ninja" \
        -DCMAKE_TOOLCHAIN_FILE="$NDK/build/cmake/android.toolchain.cmake" -DANDROID_ABI="$ABI" \
        -DANDROID_PLATFORM=android-30 -DANDROID_STL=c++_static -DCMAKE_BUILD_TYPE=Release \
        -DFETCHCONTENT_BASE_DIR="$PWD/build/_deps" >/dev/null
    "$CMAKE" --build "build/$ABI" --target cybertick_mww >/dev/null
    mkdir -p "$OUT/src/main/jniLibs/$ABI"
    "$NDK/toolchains/llvm/prebuilt/darwin-x86_64/bin/llvm-strip" --strip-unneeded \
        -o "$OUT/src/main/jniLibs/$ABI/libcybertick_mww.so" "build/$ABI/libcybertick_mww.so"
done
JAVA_HOME="${JAVA_HOME:-$(/usr/libexec/java_home -v 17)}" "$CMAKE" -S . -B build/host -G Ninja \
    -DCMAKE_MAKE_PROGRAM="$SDK/cmake/3.31.6/bin/ninja" -DCMAKE_BUILD_TYPE=Release \
    -DFETCHCONTENT_BASE_DIR="$PWD/build/_deps" >/dev/null
"$CMAKE" --build build/host --target cybertick_mww >/dev/null
mkdir -p "$OUT/native-host"
cp build/host/libcybertick_mww.* "$OUT/native-host/"
ls -l "$OUT"/src/main/jniLibs/*/libcybertick_mww.so "$OUT"/native-host/libcybertick_mww.*

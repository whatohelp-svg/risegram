#!/usr/bin/env bash
# Run in the prepared OwpenGram Android source tree.
set -euo pipefail
test "$(grep '^APP_PACKAGE=' gradle.properties)" = 'APP_PACKAGE=app.flygram.lab16'
sed -i 's/abiFilters "armeabi-v7a", "arm64-v8a", "x86", "x86_64"/abiFilters "arm64-v8a"/' TMessagesProj_AppStandalone/build.gradle
sed -i '/^    defaultConfig {$/a\        ndk { abiFilters "arm64-v8a" }' TMessagesProj/build.gradle
sed -i "s/ndk.debugSymbolLevel = 'FULL'/ndk.debugSymbolLevel = 'NONE'/g" TMessagesProj{,_AppStandalone}/build.gradle
chmod +x gradlew
./gradlew --no-daemon --max-workers=3 --console=plain -POWPENGRAM_BUILD=0 :TMessagesProj_AppStandalone:assembleAfatDebug
mkdir -p artifact
apk=FlyGram-16-Lab-arm64.apk
cp TMessagesProj_AppStandalone/build/outputs/apk/afat/debug/app.apk "artifact/$apk"
cd artifact
tools="$ANDROID_HOME/build-tools/36.0.0"
"$tools/apksigner" verify --verbose "$apk"
"$tools/aapt" dump badging "$apk" >badging.txt
grep "^package: name='app.flygram.lab16'" badging.txt
grep '^native-code:.*arm64-v8a' badging.txt
unzip -tq "$apk" 'lib/arm64-v8a/libtmessages.49.so'
sha256sum "$apk" | tee SHA256SUMS

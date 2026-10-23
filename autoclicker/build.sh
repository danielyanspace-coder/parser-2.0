#!/usr/bin/env bash
# Сборка APK без Gradle: aapt2 -> javac -> d8 -> zipalign -> apksigner
set -e

: "${ANDROID_HOME:?Задайте ANDROID_HOME (путь к Android SDK)}"
BT="$ANDROID_HOME/build-tools/35.0.0"
JAR="$ANDROID_HOME/platforms/android-34/android.jar"
P="$(cd "$(dirname "$0")" && pwd)"
OUT="$P/build"
KS="${KEYSTORE:-$P/debug.keystore}"

rm -rf "$OUT"
mkdir -p "$OUT/compiled" "$OUT/gen" "$OUT/classes" "$OUT/dex"

"$BT/aapt2" compile --dir "$P/res" -o "$OUT/compiled/res.zip"
"$BT/aapt2" link -o "$OUT/base.apk" -I "$JAR" \
  --manifest "$P/AndroidManifest.xml" --java "$OUT/gen" \
  --min-sdk-version 24 --target-sdk-version 34 \
  --version-code 1 --version-name 1.0 "$OUT/compiled/res.zip"

javac --release 11 -encoding UTF-8 -nowarn -classpath "$JAR" -d "$OUT/classes" \
  $(find "$P/src" "$OUT/gen" -name '*.java')

"$BT/d8" --release --min-api 24 --lib "$JAR" --output "$OUT/dex" \
  $(find "$OUT/classes" -name '*.class')

cp "$OUT/base.apk" "$OUT/unsigned.apk"
(cd "$OUT/dex" && zip -q -X "$OUT/unsigned.apk" classes.dex)

"$BT/zipalign" -f -p 4 "$OUT/unsigned.apk" "$OUT/aligned.apk"

if [ ! -f "$KS" ]; then
  keytool -genkeypair -keystore "$KS" -storepass android -keypass android \
    -alias autoclicker -keyalg RSA -keysize 2048 -validity 10950 \
    -dname "CN=Autoclicker, OU=App, O=App, L=NA, S=NA, C=RU"
fi

"$BT/apksigner" sign --ks "$KS" --ks-pass pass:android --key-pass pass:android \
  --v1-signing-enabled true --v2-signing-enabled true \
  --out "$P/autoclicker.apk" "$OUT/aligned.apk"

"$BT/apksigner" verify --print-certs "$P/autoclicker.apk" >/dev/null
echo "Готово: $P/autoclicker.apk"

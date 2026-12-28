#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
ANDROID_DIR="$ROOT_DIR/android-client"
DIST_DIR="$ANDROID_DIR/dist"
KEYSTORE_FILE="${CLERE_KEYSTORE_PATH:-$ANDROID_DIR/keystore.jks}"
KEYSTORE_PASS="${CLERE_KEYSTORE_PASSWORD:-clerekiosk}"
KEY_ALIAS="${CLERE_KEY_ALIAS:-clere}"
KEY_PASS="${CLERE_KEY_PASSWORD:-clerekiosk}"
VERSION_NAME="${CLERE_VERSION_NAME:-1.0.0}"
VERSION_CODE="${CLERE_VERSION_CODE:-1}"

mkdir -p "$DIST_DIR"

echo "==> Building Clere Android Kiosk APK v${VERSION_NAME} (code ${VERSION_CODE}) via Docker..."

docker run --rm \
  --platform linux/amd64 \
  -v "$ANDROID_DIR":/workspace \
  -v clere-gradle-cache:/root/.gradle \
  -w /workspace \
  -e CLERE_KEYSTORE_PATH=/workspace/keystore.jks \
  -e CLERE_KEYSTORE_PASSWORD="$KEYSTORE_PASS" \
  -e CLERE_KEY_ALIAS="$KEY_ALIAS" \
  -e CLERE_KEY_PASSWORD="$KEY_PASS" \
  -e GRADLE_USER_HOME=/root/.gradle \
  ghcr.io/cirruslabs/android-sdk:35 \
  bash -euo pipefail -c "
    if [ ! -f /workspace/keystore.jks ]; then
      echo '==> Generating local signing keystore (gitignored)...'
      keytool -genkeypair -v \
        -keystore /workspace/keystore.jks \
        -storepass \"\$CLERE_KEYSTORE_PASSWORD\" \
        -alias \"\$CLERE_KEY_ALIAS\" \
        -keypass \"\$CLERE_KEY_PASSWORD\" \
        -keyalg RSA -keysize 2048 -validity 10000 \
        -dname 'CN=Clere Kiosk, OU=SelfHosted, O=Clere, L=Local, S=Local, C=US'
    fi

    if ! command -v gradle >/dev/null 2>&1; then
      echo '==> Installing Gradle 8.9 in build container...'
      curl -fsSL https://services.gradle.org/distributions/gradle-8.9-bin.zip -o /tmp/gradle.zip
      unzip -q /tmp/gradle.zip -d /opt
      export PATH=/opt/gradle-8.9/bin:\$PATH
    fi

    gradle --no-daemon assembleRelease \
      -PclereVersionName=\"$VERSION_NAME\" \
      -PclereVersionCode=\"$VERSION_CODE\"

    cp /workspace/app/build/outputs/apk/release/app-release.apk /workspace/dist/clere-kiosk.apk

    APK_SHA=\$(sha256sum /workspace/dist/clere-kiosk.apk | awk '{print \$1}')
    CERT_SIG=\$(keytool -exportcert -keystore /workspace/keystore.jks -storepass \"\$CLERE_KEYSTORE_PASSWORD\" -alias \"\$CLERE_KEY_ALIAS\" 2>/dev/null | openssl dgst -sha256 -binary | openssl base64 | tr '+/' '-_' | tr -d '=\n')

    cat > /workspace/dist/clere-kiosk.apk.meta.json <<EOF
{
  \"version_name\": \"$VERSION_NAME\",
  \"version_code\": $VERSION_CODE,
  \"apk_sha256\": \"\$APK_SHA\",
  \"cert_signature_checksum\": \"\$CERT_SIG\"
}
EOF
  "

echo "==> Built: $DIST_DIR/clere-kiosk.apk"
cat "$DIST_DIR/clere-kiosk.apk.meta.json"

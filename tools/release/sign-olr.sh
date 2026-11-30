#!/usr/bin/env bash
set -euo pipefail
umask 077

input=${1:?unsigned APK required}
output=${2:?report directory required}
pin=${OLR_RELEASE_CERT_SHA256,,}
public_test_key=a40da80a59d170caa950cf15c18c454d47a39b26989d8b640ecd745ba71bf5dc
if [[ ! "$pin" =~ ^[0-9a-f]{64}$ || "$pin" == "$public_test_key" ]]; then
    echo 'A dedicated OLR release certificate SHA-256 is required.' >&2
    exit 1
fi

tools=$(dirname "$(find "${ANDROID_HOME:?}/build-tools" -name apksigner | sort -V | tail -1)")
work=$(mktemp -d "${RUNNER_TEMP:-/tmp}/olr-sign.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
printf '%s' "${OLR_KEYSTORE_BASE64:?}" | base64 --decode > "$work/olr.p12"
unset OLR_KEYSTORE_BASE64
keytool -exportcert -storetype PKCS12 -keystore "$work/olr.p12" -alias olr-release \
    -storepass:env OLR_KEYSTORE_PASSWORD > "$work/cert.der"
digest=$(sha256sum "$work/cert.der" | cut -d' ' -f1)
[[ "$digest" == "$pin" ]] || { echo 'The keystore certificate differs from the configured pin.' >&2; exit 1; }
openssl x509 -inform DER -in "$work/cert.der" -noout -text > "$work/cert.txt"
grep -q 'Public Key Algorithm: rsaEncryption' "$work/cert.txt"
bits=$(sed -nE 's/.*Public-Key: \(([0-9]+) bit\).*/\1/p' "$work/cert.txt")
[[ "$bits" =~ ^[0-9]+$ && "$bits" -ge 2048 ]] || { echo 'An RSA key of at least 2048 bits is required.' >&2; exit 1; }

"$tools/zipalign" -P 16 -f 4 "$input" "$work/aligned.apk"
"$tools/apksigner" sign --ks "$work/olr.p12" --ks-type PKCS12 --ks-key-alias olr-release \
    --ks-pass env:OLR_KEYSTORE_PASSWORD --key-pass env:OLR_KEYSTORE_PASSWORD \
    --v1-signing-enabled false --v2-signing-enabled true --v3-signing-enabled true \
    --out "$work/signed.apk" "$work/aligned.apk"
rm -f -- "$work/olr.p12"
unset OLR_KEYSTORE_PASSWORD
"$tools/zipalign" -c -P 16 4 "$work/signed.apk"
"$tools/apksigner" verify --min-sdk-version 26 --verbose --print-certs-pem "$work/signed.apk" > "$work/signature.txt"
grep -Fq 'v2 scheme (APK Signature Scheme v2): true' "$work/signature.txt"
grep -Fq 'v3 scheme (APK Signature Scheme v3): true' "$work/signature.txt"
"$tools/aapt2" dump badging "$work/signed.apk" > "$work/badging.txt"
"$tools/aapt2" dump xmltree --file AndroidManifest.xml "$work/signed.apk" > "$work/manifest-tree.txt"

python3 - "$work" "$pin" <<'PY'
import base64
import hashlib
from pathlib import Path
import re
import sys
from zipfile import ZipFile

work = Path(sys.argv[1])
signature = (work / "signature.txt").read_text()
pem = re.findall(r"-----BEGIN CERTIFICATE-----\s*(.*?)\s*-----END CERTIFICATE-----", signature, re.S)
digest = {hashlib.sha256(base64.b64decode("".join(cert.split()), validate=True)).hexdigest() for cert in pem}
if digest != {sys.argv[2]}:
    sys.exit(f"Unexpected verified signer certificates: {sorted(digest)}")

badging = (work / "badging.txt").read_text().splitlines()
package = next(line for line in badging if line.startswith("package:"))
fields = dict(re.findall(r"(\w+)='([^']*)'", package))
if (fields.get("name"), fields.get("versionCode"), fields.get("versionName")) != (
    "com.droiddeck.launcher.olr", "3", "0.3.0"
):
    sys.exit(f"Unexpected APK identity: {package}")
permissions = [line for line in badging if line.startswith("uses-permission")]
(work / "manifest-audit.txt").write_text("\n".join([package, *permissions]) + "\n")

with ZipFile(work / "signed.apk") as apk:
    names = [file.filename for file in apk.infolist()]
    if len(names) != len(set(names)):
        sys.exit("Duplicate APK entry")
    native = sorted(name for name in names if name.startswith("lib/") and name.endswith(".so"))
    if "lib/arm64-v8a/libolr_reclaim.so" not in native or any(
        not name.startswith("lib/arm64-v8a/") for name in native
    ):
        sys.exit("Unexpected packaged native libraries")
    with (work / "packaged-files.sha256").open("w") as hashes:
        for name in sorted(name for name in names if name.startswith(("lib/", "assets/")) and not name.endswith("/")):
            with apk.open(name) as item:
                print(hashlib.file_digest(item, "sha256").hexdigest(), name, file=hashes)
PY

mkdir -p "$output"
cp "$work/signed.apk" "$output/Onimusha-Lite-Runtime-v0.3.0.apk"
cp "$work/"{signature.txt,manifest-audit.txt,manifest-tree.txt,packaged-files.sha256} "$output/"
(cd "$output" && sha256sum Onimusha-Lite-Runtime-v0.3.0.apk > SHA256SUMS)

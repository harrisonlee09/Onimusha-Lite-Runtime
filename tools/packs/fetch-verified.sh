#!/usr/bin/env bash
set -euo pipefail
url=${1:?URL required}
expected=${2:?SHA-256 required}
destination=${3:?destination required}
[[ "$expected" =~ ^[a-f0-9]{64}$ ]] || { echo 'Invalid download SHA-256' >&2; exit 1; }
cache=${DROIDDECK_PACK_CACHE:-"$HOME/.cache/droiddeck-pack-inputs"}
mkdir -p "$cache" "$(dirname "$destination")"
kept="$cache/$expected"
verify() {
    if command -v sha256sum >/dev/null; then
        echo "$expected  $1" | sha256sum -c - >/dev/null 2>&1
    else
        echo "$expected  $1" | shasum -a 256 -c - >/dev/null 2>&1
    fi
}
if [ -f "$kept" ] && verify "$kept"; then
    echo "Verified pack input cache hit: $expected"
else
    part=$(mktemp "$cache/$expected.part.XXXXXX")
    trap 'rm -f "$part"' EXIT
    urls=("$url")
    case "$url" in
        https://repo.maven.apache.org/maven2/*)
            urls+=("https://repo1.maven.org/maven2/${url#https://repo.maven.apache.org/maven2/}")
            ;;
    esac
    status=1
    for candidate in "${urls[@]}"; do
        if curl -fsSL --retry 4 --retry-all-errors --connect-timeout 15 --max-time 180 --retry-max-time 240 \
            -o "$part" "$candidate"; then
            verify "$part" || { echo "Checksum mismatch for $candidate" >&2; exit 1; }
            status=0
            break
        else
            status=$?
            printf 'Cannot fetch checksum-pinned pack input %s (curl exit %s)\n' "$candidate" "$status" >&2
        fi
    done
    if (( status != 0 )); then
        printf '::error::Cannot fetch checksum-pinned pack input %s (curl exit %s)\n' "$url" "$status" >&2
        exit "$status"
    fi
    if [ -d "$kept" ]; then
        rm -rf -- "$kept"
    fi
    mv -f "$part" "$kept"
    echo "Downloaded and verified pack input: $expected"
fi
cp "$kept" "$destination"
verify "$destination" || { echo 'Copied pack input checksum mismatch' >&2; exit 1; }

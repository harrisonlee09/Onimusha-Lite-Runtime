#!/usr/bin/env bash
set -euo pipefail
. tools/linuxfs/debian-image.env

archive=$(mktemp -t droiddeck-debian.XXXXXX.tar.zst)
trap 'rm -f "$archive"' EXIT
curl -fsSL --retry 3 --max-time 120 \
  "https://github.com/Droid-Deck/DroidDeck/releases/download/${DEBIAN_IMAGE_TAG}/${DEBIAN_IMAGE_ASSET}" \
  -o "$archive"
printf '%s  %s\n' "$DEBIAN_IMAGE_SHA256" "$archive" | sha256sum -c -
zstd -dc "$archive" | docker load
docker image inspect public.ecr.aws/docker/library/debian:bullseye --format '{{.Id}}'

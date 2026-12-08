#!/usr/bin/env bash
# build_android_kit.sh - MAINTAINER (Linux): builds the recompilation kit of the Android app in a Docker container
# (tools/dev/build_android_kit.ps1 on Windows). Same result: <root>/_prepare/android-kit.
#   bash tools/dev/build_android_kit.sh [--version V] [--only llvm|python|harness|assemble ...] [--jobs N] [--clean]
#                                       [--rebuild-image]
# Needs Docker with permission for this user (docker group or rootless). The build is kept in the Docker volume
# tsukire-android-kit-work; the files of the result belong to this user.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
KITSRC="$ROOT/tools/dev/android_kit"
VOLUME=tsukire-android-kit-work

rebuild=0
args=(--repo /repo --work /work --out /prepare/android-kit --owner "$(id -u):$(id -g)")
while [ $# -gt 0 ]; do
    case "$1" in
        --rebuild-image) rebuild=1; shift ;;
        --clean) args+=(--clean); shift ;;
        --version|--only|--jobs) args+=("$1" "$2"); shift 2 ;;
        -h|--help) sed -n '2,8p' "${BASH_SOURCE[0]}"; exit 0 ;;
        *) echo "ERROR: unknown option $1"; exit 2 ;;
    esac
done

command -v docker >/dev/null || { echo "ERROR: docker not found"; exit 1; }
docker version --format '{{.Server.Os}}' >/dev/null 2>&1 || { echo "ERROR: Docker is not running (or this user cannot use it)"; exit 1; }
image="tsukire-android-kit:$(sha256sum "$KITSRC/Dockerfile" | cut -c1-12)"
if [ $rebuild -eq 1 ] || ! docker image inspect "$image" >/dev/null 2>&1; then
    echo "== building the image $image (once: Android SDK tools, NDKs, .NET SDK)"
    if [ $rebuild -eq 1 ]; then docker build --no-cache -t "$image" -f "$KITSRC/Dockerfile" "$KITSRC"
    else docker build -t "$image" -f "$KITSRC/Dockerfile" "$KITSRC"; fi
fi
mkdir -p "$ROOT/_prepare"
docker run --rm -t \
    --mount "type=bind,source=$ROOT,target=/repo,readonly" \
    --mount "type=bind,source=$ROOT/_prepare,target=/prepare" \
    --mount "type=volume,source=$VOLUME,target=/work" \
    "$image" bash -c "tr -d '\r' < /repo/tools/dev/android_kit/build_kit.sh > /tmp/build_kit.sh && bash /tmp/build_kit.sh $(printf '%q ' "${args[@]}")"
echo
echo "Next: bash tools/android/build_apk.sh -Kit"

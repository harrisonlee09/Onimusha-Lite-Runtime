#!/usr/bin/env bash
set -euo pipefail

source_dir=$(realpath "${1:?expected a recursive VKD3D-Proton checkout}")
build_dir=$(realpath -m "${2:?expected a new build directory}")
mode=${3:-experimental}
patch_dir=$(dirname "$(realpath "$0")")
if [[ -d "$patch_dir/patches" ]]; then patch_dir="$patch_dir/patches"; fi
patches=()
commit=71cae091b06571e51446cf2a937f0b04c237c04d

cd "$source_dir"
[[ "$(git rev-parse HEAD)" == "$commit" ]]
[[ -z "$(git status --porcelain --untracked-files=no)" ]]
if git submodule status --recursive | grep -Eq '^[-+U]'; then
    echo 'Initialize recursive submodules at their pinned revisions.' >&2
    exit 1
fi

case "$mode" in
    experimental|phase1)
        patches=("$patch_dir/vkd3d-pso-slots.patch" "$patch_dir"/phase1-*.patch)
        if [[ "$mode" == experimental ]]; then
            patches+=("$patch_dir"/phase3-*.patch)
        fi
        git apply --check "${patches[@]}"
        git apply "${patches[@]}"
        trap 'git apply --reverse "${patches[@]}"' EXIT
        ;;
    baseline) ;;
    *) echo "Unknown mode: $mode" >&2; exit 2 ;;
esac

meson setup "$build_dir" --cross-file build-arm64x.txt --buildtype release -Denable_trace=true
meson compile -C "$build_dir"

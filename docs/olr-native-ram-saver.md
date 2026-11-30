# OLR Native RAM Saver

The reported S24 Ultra run gained 1,507 MiB in about seven seconds, reached a 4,267 MiB KGSL peak and had 16 MiB MemFree before LMKD termination. Coil released 4.81 MiB. These counters do not attribute the GPU increase to pipeline compilation, textures, or allocator fragmentation.

## Source and licensing

The supplied BananaNative v0.3.54 source ZIP has SHA-256 `24523f4956735ecddde389381c859785d4129c99de42851806d0522dd232943f`. Its root MIT license credits seedds, Swap2-Native contributors and EddizEge for the Anka Native file-backed pools. The experiment reimplements the concurrency limit using VKD3D’s own pthread platform interface. It imports no Banana Native or Banana Native third-party code. The VKD3D changes retain the upstream LGPL notice and the corresponding source bundle includes the pinned input repositories and their license files.

The installed Onimusha log identifies VKD3D 3.2.0 at `71cae091b06571e51446cf2a937f0b04c237c04d`. The public DroidDeck-Proton 11-14.2 tag still points its VKD3D submodule at `cae8353ed7959c448ac976342052de1ec2b81715`. Its published aarch64 build-info identifies the Wine/SDK inputs and selected Wine binary hashes, with no VKD3D build flags or VKD3D hash. The experiment uses the logged upstream revision and its pinned Vulkan/SPIR-V/dxil-spirv dependencies. It is an independent build whose compatibility with the installed DLL pair requires a device test. [Proton tag](https://github.com/Droid-Deck/DroidDeck-Proton/tree/DroidDeck-Proton-11-14.2) [Upstream VKD3D](https://github.com/HansKristian-Work/vkd3d-proton/tree/71cae091b06571e51446cf2a937f0b04c237c04d)

## Native integration

| Phase | Source findings and status |
| --- | --- |
| A. Pipeline gate | Banana Native `vka_pso.c` and `vka_psogate.h` gate frame-dependent async work, speculative optimization and prewarm. They prioritize waiting frame work and serialize known heavy jobs. Slot count uses MemAvailable and map headroom. Turnip defaults to one; Strong sets one as the default cap for every driver. VKD3D has synchronous driver calls that may be invoked by more than one game thread. The OLR patch limits overlapping graphics/compute calls in `state.c`, including its compile-required retries and graphics variants. It leaves driver-internal workers, SPIR-V conversion, meta, work graphs and ray tracing outside the gate. |
| B. File-backed memory | `GameSettings` stores the mode and `GameActivity` passes three Banana-specific variables. `hle_nvn.c` calls the file-backed hook at pool initialization. `vka_mem.c` coordinates protected writes, stages copies and remaps them over eligible unplaced pools. Placement and finalization undo file ownership. `vka_fileback.h` tracks extents. This depends on ownership and write interception across NVN pool lifetimes. No equivalent CPU-only cache with proven write and unmap semantics was identified in the installed Wine/FEX/VKD3D path. No arbitrary remap is included. |
| C. Soft textures | `vka_tex.c` and `vka_soft.h` gate eligibility and omit fine mip levels in a derived image. A copy touching omitted data can cause a rebuild from the original guest backing. The Android path does not reclaim level-zero guest pages. OLR lacks that NVN replay ownership and a verified Onimusha/REFramework streaming-budget control. No D3D12 resource description change is included. |
| D. GPU image pool | `vka_imgmem.c` pools eligible sub-4 MiB images in 64 MiB blocks, excludes images requiring or preferring dedicated memory, coalesces free extents and keeps one empty block per type. VKD3D already checks dedicated requirements, suballocates eligible textures and releases wholly empty chunks. No measured fragmentation supports a second pool or smaller chunks. |
| E. Zero-sharing | `vka_zshare.h`, `vka_texown.h`, `vka_imgmem.c` and `vka_tex.c` coordinate shared backing, detachment, descriptor re-dirtying and deferred release. In the supplied source `img_own` can return 0 after allocation failure and callers can proceed without honoring the result. This path was not imported. |

`vka.h` describes the replay interface and `vka_ctl.c` applies queued overrides at a frame boundary and collects allocator/texture stats. The VKD3D experiment reads its slot count once at process initialization on first use. It does not reinterpret Banana settings or model graphics heap limits.

## Build and validation

The Vulkan patch and reproducible build recipe are in `tools/native-ram-saver/`. Use the clean pinned checkout with recursive submodules, llvm-mingw UCRT 20261117, Meson 1.12.1, Ninja 1.13.2 and glslang 15.1.0. The recipe uses upstream's `build-arm64x.txt` and `-Denable_trace=true`. The baseline and experimental ARM64X DLL pairs both linked successfully. LLVM PE inspection found ARM64EC hybrid metadata and matching import/export names. Their `d3d12.dll` files are byte-identical, and the modified `d3d12core.dll` contains the new gate. Use the DLL pair from a single variant.

The seven Banana Native Makefile targets passed independently with Debian GCC 14.2, ASan and UBSan. The Makefile's `CLANG` override used `gcc -no-pie -Wno-misleading-indentation` because the NDK compiler lacks Linux host sanitizer runtimes. The source and test recipes were unchanged. Tests were texlimit, zshare, soft, fileback, imgmem, psogate and lowram. The OLR mock driver test verified shared graphics/compute concurrency at caps 1, 2 and 4, unchanged concurrency when unset or invalid, and release of a slot and preservation of the driver result on errors. Neither host test exercises Wine or Turnip.

## Device A/B and rollback

Use a separate copy of the compatibility tool. Preserve the installed Proton build, Wine prefix, shader cache, game saves and Steam settings. Replace only the ARM64X `d3d12.dll` and `d3d12core.dll` pair in that copy after locating the active architecture-specific copies; check the game log to ensure it loads the new pair. Do not mix DLLs from the baseline and experimental builds. First compare the original installed tool against the independent baseline. Then compare the patched pair with the variable unset against the same pair with Steam launch option `OLR_VKD3D_PSO_SLOTS=1 %command%`. Unset or any other value preserves uncapped behavior; 2 and 4 can be tested separately. Remove the launch option and reselect the original Steam compatibility tool to roll back. Treat any startup hang, Vulkan error or output difference as a compatibility failure.

Keep Proton, Turnip, resolution and shader-cache conditions constant across the gate comparison. Compare cold and warm runs separately, including compiler peak concurrency and native memory, compilation wall time, KGSL peak, minimum MemFree/MemAvailable, menu 60 seconds, gameplay 20 minutes, rendering integrity, FPS, stutter and I/O. The S24 Ultra results and 2,500–3,000 MiB target remain unverified.

## Phase 1 bundle

The Phase 1 Artifact contains a baseline DLL pair and an integrated experimental DLL pair. Leave Steam and Proton stopped before switching either pair. Extract the Artifact, check `sha256sum -c SHA256SUMS`, and use a dedicated copy of your Steam compatibility tool. Substituting that copy's actual ARM64X DLL directory in the following commands keeps the official Proton installation available:

```bash
python3 swap-dlls.py install '/path/to/copied-proton/active-arm64x-dll-directory'
python3 swap-dlls.py rollback '/path/to/copied-proton/active-arm64x-dll-directory'
```

The script verifies the packaged pair before it writes, retains the original pair inside the copied tool, and refuses rollback over a third-party DLL change. Game files, the Wine prefix and Steam Cloud are outside this script's scope.

Keep all variables unset for the first run with the experimental pair. Test the PSO cap and the optional pool change one at a time, then together. `OLR_GPU_MEMORY_POOL=1` reduces how many unused scratch buffers VKD3D retains after the original GPU lifetime checks. See `phase1-pool.md` for the accounting and limitations. The app and Turnip binary remain the existing versions. No allocation limit is applied to active images.

`OLR_FILEBACK=1` allows VKD3D to spill selected newly serialized immutable CPU-side pipeline-cache blobs to bounded temporary file mappings. This shifts eligible anonymous allocations to file-backed storage after a successful write and mapping, with existing heap storage retained on failure. Try it separately and watch storage I/O and shader-loading time. It does not change active GPU allocations. The integrated pair adds the Windows file write and flush imports required for this path.

Phase 1 omits the live engine texture cache budget until its control point and units are verified. The OTRS texture experiment is a separate offline asset transformation. The existing Turnip IR3 change is unaffected. See `olr-native-texture-research.md` for the texture budget and zero-sharing blockers.

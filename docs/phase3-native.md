# OLR Phase 3 install, tests and rollback

Phase 3 is a native DLL and diagnostic-tools experiment on top of VKD3D-Proton 3.2.0 at `71cae091b06571e51446cf2a937f0b04c237c04d`. The build keeps Phase 1 PSO throttling, fixed scratch pool and fileback features. Phase 2 OTRS and the existing Turnip IR3 build remain independent. There is no new APK, Wine component or Turnip component in this package.

Extract the GitHub Artifact into an executable Linux directory and check `sha256sum -c SHA256SUMS`. Stop the game and its Proton session. Use a dedicated Steam compatibility-tool copy and locate the active ARM64X `d3d12` DLL directory before replacing the DLL pair:

```sh
python3 swap-dlls.py install "/path/to/copied-proton/active-dlls"
python3 swap-dlls.py rollback "/path/to/copied-proton/active-dlls"
```

The package's `baseline/` pair is rebuilt from the Phase 1 patch set and the same toolchain for comparison. The installer preserves the original local pair in the copy. Reselect the original compatibility tool and remove any experimental environment variables to revert the test. Do not mix DLLs from different builds.

## P0. Confirm what the game reads

From the same Linux process namespace, capture syscall activity for the two exact archive paths. The bundled script needs a strace version with `--syscall-limit` and permission to trace the selected process. Use the existing verified launch command with the capture wrapper, or use `--pid` for an already-running process when permitted. Preserve the official archives and their names.

```sh
python3 tools/pak-trace.py capture \
  --archive p001="/game/re_chunk_000.pak.patch_001.pak" \
  --archive p002="/game/re_chunk_000.pak.patch_002.pak" \
  --output pak.jsonl --raw pak-private.strace --pid PID
python3 tools/pak-trace.py analyze \
  --archive p001="/game/re_chunk_000.pak.patch_001.pak" \
  --archive p002="/game/re_chunk_000.pak.patch_002.pak" --input pak.jsonl
```

Keep the raw log local. If tracing ends before sanitization, use the `sanitize` subcommand with the same two archive arguments, the raw `--input`, and a new `--output`. An open shows discovery, mapped ranges show virtual mappings and positioned reads can show payload coverage. They do not independently identify which loaded texture the renderer sampled. Archive open order alone does not establish resource priority. A conflict must be correlated by an entry present in both archives and its reads. To verify actual texture use, compare patch absent/present against a known visible material in a repeatable scene and, where supported, correlate the affected entry with a renderer capture or the resulting resource dimensions. No device trace is in this Artifact.

## P0. Memory profiler

In the Linux session, run the sampler while launching the game through ordinary Steam:

```sh
python3 tools/memory-profiler.py "$HOME/phase3-baseline.jsonl" --samples 900 --interval 1
```

The sampler records MemAvailable, MemFree, SwapTotal and SwapFree in KiB, PSI, per-zram-device resident bytes, device-wide KGSL bytes, visible unique DMA-BUF inode sizes, and lower-frequency per-PID RSS/PSS/SwapPss for Wine, FEX, Steam, WebHelper, Gamescope and the launcher when visible. Permission-restricted and unsupported fields remain empty. DMA-BUF and KGSL can overlap; PSS, swap usage and zram resident memory are separate scopes. Do not sum them. JSON Lines are flushed at each line and synced about every five seconds.

For the native allocation experiment, use `OLR_VK_ALLOCATION_PROFILE=1 VKD3D_DEBUG=info` and route VKD3D logging to a dedicated per-run location with the existing `VKD3D_LOG_FILE`. Leave `VKD3D_LOG_BUFFERED` unset for crash capture. The compiled DLL emits `OLR_VK_PROFILE`, `OLR_VK_HEAP` and `OLR_PSO_PROFILE`. Memory values refer to tracked VKD3D backing allocations and optional VK_EXT_memory_budget driver estimates. Neither is a system-wide GPU total. See the profiler notes included in the Artifact for exact scope.

## P1. Scratch Pool V2

Start the sampler with an unused status filename. For device testing use the absolute filename of the Linux copy, visible in Wine as an existing mapped drive path.

```sh
python3 tools/memory-profiler.py "$HOME/phase3-adaptive.jsonl" \
  --pressure-file "$HOME/olr-pressure" --thresholds 2500 1800 1200
```

Set `OLR_SCRATCH_V2=1` and `OLR_SCRATCH_V2_FILE` to the Wine-side path to enable V2. The status level is 0–3. The sampler escalates on available-RAM thresholds and can promote pressure when KGSL rises quickly or full PSI coincides with zram growth. Recovery has a 192 MiB margin and at least five seconds per downshift. Native caching limits are 4/2/1/0 idle buffers by level, with a device-wide idle-byte limit. Existing command allocator recycling remains the lifetime boundary. A missing, invalid or stale file falls back to level 0. The Phase 1 fixed scratch pool is still selectable with `OLR_GPU_MEMORY_POOL=1` and V2 off. Phase 1 `OLR_VKD3D_PSO_SLOTS=1/2/4` and `OLR_FILEBACK=1` remain independent. There is no new forced wait, startup prioritization, or eviction of active resources.

## Comparison and unresolved questions

User-provided Phase 1 readings were 3923 MiB KGSL, 1016 MiB MemAvailable and 6495 MiB swap used. Phase 1 plus the generated Phase 2 PAK was 4006, 887 and 7417 MiB respectively. These runs were not a controlled A/B. The LMKD log confirms foreground-process termination after the min2x watermark was breached, without identifying a particular Vulkan allocation as its cause. Phase 2's estimated BC payload reduction is not a measured residency change.

With the same Proton, driver, save, shader-cache condition and resolution, capture in order: baseline; exact PAK trace; profiler alone; V2 with the writer stopped (normal/default tier) and with the writer running; then the supported switches together. Compare matching load stages. Record KGSL peak, MemAvailable minimum, zram resident peak, loading duration and completion, followed by ten minutes of gameplay. The 20% peak reduction target and at least 1500 MiB available RAM are unverified. Retain exact configuration, raw counters and event timestamps for later charts.

Do not reduce quality further until patch_002 resource use is established. Existing Steam software-compositing support is selected via the OLR setup profile and per-session `DD_OLR_STEAM_SOFTWARE=1` in the launcher. No additional process termination, FEX code eviction, Steam authentication change or Wine cache clearing is included. The Vulkan compatibility investigation is shipped separately. No Win32 thunk behavior was changed.

# Adaptive idle scratch cache

Set `OLR_SCRATCH_V2=1` and set `OLR_SCRATCH_V2_FILE` to the absolute Wine DOS path of the session pressure status file. For a status file written to `/tmp/olr-pressure` in the same Linux environment visible to Wine, the default Wine drive mapping gives `Z:\tmp\olr-pressure`. The writer publishes one ASCII tier digit and a line feed by atomic file replacement. The reader validates the exact size, contents and modification time of the same open file. It uses the normal-tier cap if the file is absent, invalid or older than 10 seconds. A future-dated file is invalid.

V2 samples on scratch-buffer returns, at most twice per second per device. The session governor owns threshold selection, optional signal validity, hysteresis and recovery cooldown. The cache consumes only the tier. It cannot infer Android pressure from a Windows memory report.

| Tier | Idle buffers per kind | Idle bytes across each device |
| --- | ---: | ---: |
| Normal | 4 | 16 MiB |
| Pressure | 2 | 8 MiB |
| High | 1 | 4 MiB |
| Critical | 0 | 0 MiB |

Tighter tiers trim buffers already in idle lists. The aggregate byte limit retires the largest eligible blocks first when necessary. A returning buffer is admitted only if it meets both the per-kind and combined limits. Oversized scratch requests still allocate at the existing dispatch point and bypass cache admission on return. The implementation keeps the existing memory-type-compatible lookup for reuse. No command allocator ownership, Vulkan flags or fence waits change. Eviction detaches only device-owned idle entries under the existing device mutex, then releases them outside it through VKD3D's normal memory allocator. Native polling and disposal run only at existing scratch return points, so the cap does not provide immediate reclamation when no buffers return.

The `OLR scratch v2` log records tier, status freshness, retained bytes and cumulative counts of allocations, reuse and frees. Samples describe logical idle backing and call counts. Underlying shared allocator chunks and active GPU allocations can remain resident, and physical KGSL reduction requires an S24 Ultra comparison. The existing PSO slot gate is independent. V2 does not stall pipeline creation or lower its concurrency automatically.

Unset `OLR_SCRATCH_V2` and restart the game to restore the previous path. `OLR_GPU_MEMORY_POOL=1` then selects the Phase 1 fixed four-per-kind limit. With that variable unset, VKD3D uses the original limits. V2 takes precedence while enabled.

The mock host test uses ASan and UBSan to exercise all four caps, regular and larger blocks, the sample interval, cache reuse, shrinkage, release outside the mutex and fallback for stale or invalid samples. The ARM64X compiler accepted the modified `device.c` with the original Meson compilation flags. Runtime behavior on Wine and physical GPU memory reduction need device testing.

```sh
python3 tools/native-ram-saver/test-scratch-pool-v2.py <vkd3d-source>/libs/vkd3d/device.c <vkd3d-source>/libs/vkd3d/vkd3d_private.h
```

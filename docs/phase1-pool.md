# GPU scratch pool experiment

Set `OLR_GPU_MEMORY_POOL=1` to retain at most four idle VKD3D device scratch buffers per kind after a command allocator returns them. With the standard 1 MiB block size, the three pool limits fall from 32, 128 and 32 to four each, or 192 MiB to 12 MiB of logical idle-buffer capacity per device. These limits do not predict the underlying Vulkan allocation residency or a KGSL reduction of 180 MiB. Shared allocator chunks can stay resident while they have live suballocations.

The patch reuses the existing compatible-memory-type lookup, suballocator and overflow destruction path. Return and fence semantics, block sizes and memory alignment stay as in upstream. Buffers exceeding the opt-in cache limit are destroyed outside the device mutex at the original return point. The device can still allocate new buffers when work needs them. This trades potentially higher allocation frequency for lower idle retention. The experiment does not apply a texture heap cap or change Turnip, its BO allocator, or its IR3 compatibility patch.

Unset the variable or set it to `0`, then restart the game to restore upstream cache limits. Any value other than `1` also keeps the upstream limits. Compare the same DLL and PSO settings with the variable off and on, collecting peak KGSL, exit state, loading times, FPS and stutter on the S24 Ultra.

Run the mock-host test after applying the patch. It exercises the patched init/get/return paths for all three kinds with unset, off, invalid and on values, verifies cache hits and oversized-buffer releases, and checks that overflow destruction runs outside the mutex.

```sh
python3 tools/native-ram-saver/test-idle-scratch-pool.py <vkd3d-source>/libs/vkd3d/device.c <vkd3d-source>/libs/vkd3d/vkd3d_private.h
```

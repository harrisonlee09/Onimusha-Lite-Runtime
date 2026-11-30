# Phase 1 file-backed CPU cache

Set `OLR_FILEBACK=1` in the game process environment to opt in. Unset it or use `0` to keep the existing allocator. Restart the game after changing it. This switch is independent of the PSO slots and GPU allocator settings.

The patch moves eligible, newly serialized pipeline-state, compressed SPIR-V and serialized driver-cache blobs from anonymous heap storage to read-only file views before publishing them in the internal disk-cache library. The driver cache data here is a CPU serialization produced by the driver. Live Vulkan buffers, JIT code, DMA-BUFs, guest memory and graphics resources remain outside this path. Existing read-only cache entries already use file mapping.

The working buffer is serialized only once. The temporary file is exclusive and resides beside the active pipeline disk cache. Each spill is 256 KiB to 64 MiB, with at most 128 MiB and 64 concurrent file views per process. Linux reserves the extent with `posix_fallocate`, writes and synchronizes it, advises discard of clean cache pages and maps it read-only. Windows uses a checked write of the full extent and `FlushFileBuffers` before creating the read-only view. It leaves page reclamation to the operating system. The original heap buffer remains valid until that view exists. A storage, write, sync or mapping error retains the heap buffer and stops further spill attempts in the process. Duplicate entries and cache teardown use the original ownership points and release temporary mappings there. Linux unlinks the temporary file before the first write and Windows requests delete-on-close.

The optimization changes the backing of retained CPU bytes. During conversion both the original heap and page cache may briefly reside in RAM. Additional writeback and refaults can hurt loading time. Savings depend on what the title serializes, filesystem backing and actual pressure. This is an opt-in experiment and no S24 Ultra result is established.

## Verification

After applying `phase1-fileback.patch` to VKD3D-Proton 3.2.0 at `71cae091b06571e51446cf2a937f0b04c237c04d`, run:

```sh
python3 tools/native-ram-saver/test-fileback.py /path/to/patched/vkd3d
```

The Linux harness exercises the production helpers under ASan and UBSan. Tested cases are the disabled path, byte-for-byte readback after the temporary file is unlinked, quota recovery at release and fallback with a 1 KiB file limit. The patched `cache.c` and `file_utils.c` also compiled locally using the existing ARM64X build flags. Wine/Android correctness and performance require the device A/B run.

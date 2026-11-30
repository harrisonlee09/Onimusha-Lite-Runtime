#!/usr/bin/env python3
"""Exercise the patched device scratch-pool admission and reuse on a Linux host."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

device = Path(sys.argv[1])
source = device.read_text()
constants = "\n".join(
    line for line in Path(sys.argv[2]).read_text().splitlines()
    if line.startswith("#define VKD3D_SCRATCH_BUFFER_")
)
idle = source[source.index("HRESULT d3d12_device_get_scratch_buffer("):
              source.index("uint64_t d3d12_device_get_descriptor_heap_gpu_va(")]
init = source[source.index("static void vkd3d_scratch_pool_init("):
              source.index("static HRESULT d3d12_device_create_sparse_init_timeline(")]
preamble = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>

#define WARN(...) ((void)0)
#define INFO(...) ((void)0)
#define FIXME(...) ((void)0)
#define S_OK 0
#define VK_DRIVER_ID_NVIDIA_PROPRIETARY 4
#define VKD3D_CONFIG_FLAG_IS_SET(flag) 0

typedef int HRESULT;
typedef uint64_t VkDeviceSize;
enum vkd3d_scratch_pool_kind {
    VKD3D_SCRATCH_POOL_KIND_DEVICE_STORAGE,
    VKD3D_SCRATCH_POOL_KIND_INDIRECT_PREPROCESS,
    VKD3D_SCRATCH_POOL_KIND_UNIFORM_UPLOAD,
    VKD3D_SCRATCH_POOL_KIND_COUNT,
};

struct vkd3d_scratch_buffer {
    struct {
        struct { VkDeviceSize size; } resource;
        struct { uint32_t vk_memory_type; } device_allocation;
    } allocation;
    VkDeviceSize offset;
};
struct d3d12_device_scratch_pool {
    struct vkd3d_scratch_buffer scratch_buffers[VKD3D_SCRATCH_BUFFER_COUNT_INDIRECT_PREPROCESS];
    size_t scratch_buffer_count, scratch_buffer_size, high_water_mark;
    VkDeviceSize block_size;
};
struct d3d12_device {
    pthread_mutex_t mutex;
    struct d3d12_device_scratch_pool scratch_pools[VKD3D_SCRATCH_POOL_KIND_COUNT];
    struct {
        struct { int driverID; } vulkan_1_2_properties;
        struct { bool deviceGeneratedCommands; } device_generated_commands_features;
    } device_info;
};

static size_t allocations, releases;

static HRESULT d3d12_device_create_scratch_buffer(struct d3d12_device *device,
        enum vkd3d_scratch_pool_kind kind, VkDeviceSize size, uint32_t memory_types,
        struct vkd3d_scratch_buffer *scratch)
{
    (void)device; (void)kind; (void)memory_types;
    ++allocations;
    *scratch = (struct vkd3d_scratch_buffer){.allocation.resource.size = size};
    return S_OK;
}

static void d3d12_device_destroy_scratch_buffer(struct d3d12_device *device,
        const struct vkd3d_scratch_buffer *scratch)
{
    assert(scratch->allocation.resource.size);
    assert(pthread_mutex_trylock(&device->mutex) == 0);
    pthread_mutex_unlock(&device->mutex);
    ++releases;
}

static bool vkd3d_get_env_var(const char *name, char *out, size_t size)
{
    const char *value = getenv(name);
    if (!value || strlen(value) >= size)
        return false;
    strcpy(out, value);
    return true;
}
"""
test = r"""
int main(int argc, char **argv)
{
    struct d3d12_device device = {.mutex = PTHREAD_MUTEX_INITIALIZER};
    assert(argc == 2);
    bool capped = strcmp(argv[1], "1") == 0;

    vkd3d_scratch_pool_init(&device);
    for (unsigned int kind = 0; kind < VKD3D_SCRATCH_POOL_KIND_COUNT; ++kind)
    {
        struct d3d12_device_scratch_pool *pool = &device.scratch_pools[kind];
        struct vkd3d_scratch_buffer buffer = {.allocation.resource.size = pool->block_size};
        const size_t expected = capped ? 4u : (kind == VKD3D_SCRATCH_POOL_KIND_INDIRECT_PREPROCESS
                ? VKD3D_SCRATCH_BUFFER_COUNT_INDIRECT_PREPROCESS : VKD3D_SCRATCH_BUFFER_COUNT_DEFAULT);
        size_t before = releases;
        assert(pool->scratch_buffer_size == expected);
        for (size_t i = 0; i < expected + 6; ++i)
            d3d12_device_return_scratch_buffer(&device, kind, &buffer);
        assert(pool->scratch_buffer_count == expected && releases - before == 6);
        assert(d3d12_device_get_scratch_buffer(&device, kind, pool->block_size, 1, &buffer) == S_OK);
        assert(allocations == kind);
        assert(pool->scratch_buffer_count == expected - 1 && buffer.offset == 0);

        assert(d3d12_device_get_scratch_buffer(&device, kind, pool->block_size + 1, 1, &buffer) == S_OK);
        assert(allocations == kind + 1);
        d3d12_device_return_scratch_buffer(&device, kind, &buffer);
        assert(pool->scratch_buffer_count == expected - 1 && releases - before == 7);
    }
    pthread_mutex_destroy(&device.mutex);
}
"""

with tempfile.TemporaryDirectory() as temp:
    path = Path(temp)
    (path / "pool.c").write_text(constants + "\n" + preamble + idle + init + test)
    binary = path / "pool"
    subprocess.run(
        ["cc", "-O1", "-g", "-no-pie", "-fsanitize=address,undefined", "-pthread", str(path / "pool.c"), "-o", str(binary)],
        check=True,
    )
    for value in ("", "0", "invalid", "1"):
        env = os.environ.copy()
        env.pop("OLR_GPU_MEMORY_POOL", None)
        if value:
            env["OLR_GPU_MEMORY_POOL"] = value
        subprocess.run([str(binary), value], check=True, env=env, timeout=10)
        print(f"scratch pool {value or 'unset'}: pass")

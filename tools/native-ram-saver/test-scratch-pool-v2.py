#!/usr/bin/env python3
"""Exercise V2 status input, cache transitions, byte limits and releases on a Linux host."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

device = Path(sys.argv[1])
source = device.read_text()
state = Path(sys.argv[2]).read_text().split("struct olr_scratch_state\n", 1)[1].split("};", 1)[0]
pressure_header = device.with_name("olr_scratch_pressure.h")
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
#include <stdio.h>
#include <utime.h>
#include "olr_scratch_pressure.h"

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
""" + "struct olr_scratch_state\n" + state + "};\n" + r"""
struct d3d12_device {
    pthread_mutex_t mutex;
    struct d3d12_device_scratch_pool scratch_pools[VKD3D_SCRATCH_POOL_KIND_COUNT];
    struct olr_scratch_state olr_scratch;
    struct {
        struct { int driverID; } vulkan_1_2_properties;
        struct { bool deviceGeneratedCommands; } device_generated_commands_features;
    } device_info;
};

static size_t allocations, releases;
static uint64_t test_now;
static uint64_t vkd3d_get_current_time_ns(void) { return test_now; }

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
#define SAMPLE_NS 500000000ull
#define MB (1ull << 20)

static void write_status(const char *path, const char *content, time_t age)
{
    FILE *file = fopen(path, "w");
    assert(file);
    assert(fputs(content, file) >= 0);
    assert(fclose(file) == 0);
    if (age)
    {
        time_t stamp = time(NULL) - age;
        struct utimbuf timestamps = {stamp, stamp};
        assert(!utime(path, &timestamps));
    }
}

static void fill(struct d3d12_device *device)
{
    unsigned int kind, i;
    for (kind = 0; kind < VKD3D_SCRATCH_POOL_KIND_COUNT; ++kind)
    {
        struct vkd3d_scratch_buffer buffer = {
            .allocation.resource.size = device->scratch_pools[kind].block_size,
        };
        for (i = 0; i < 4; ++i)
            d3d12_device_return_scratch_buffer(device, kind, &buffer);
    }
}

int main(int argc, char **argv)
{
    struct d3d12_device device = {.mutex = PTHREAD_MUTEX_INITIALIZER};
    const struct vkd3d_scratch_buffer incoming = {.allocation.resource.size = MB};
    struct d3d12_device_scratch_pool *pool = &device.scratch_pools[0];
    struct vkd3d_scratch_buffer buffer;
    unsigned int threshold = 99;
    size_t before;

    assert(argc == 3);
    device.device_info.vulkan_1_2_properties.driverID = atoi(argv[2]);
    write_status(argv[1], "0\n", 0);
    assert(olr_scratch_read_pressure(argv[1], &threshold) && threshold == 0);
    vkd3d_scratch_pool_init(&device);
    assert(device.olr_scratch.enabled);
    fill(&device);
    assert(olr_scratch_retained_bytes(&device) <= 16 * MB);
    assert(pool->scratch_buffer_count == 4);
    assert(device.olr_scratch.status_valid);

    assert(d3d12_device_get_scratch_buffer(&device, 0, MB, 1, &buffer) == S_OK);
    assert(!allocations && device.olr_scratch.reused == 1);
    d3d12_device_return_scratch_buffer(&device, 0, &buffer);
    assert(pool->scratch_buffer_count == 4);
    write_status(argv[1], "1\n", 0);

    d3d12_device_return_scratch_buffer(&device, 0, &incoming);
    assert(device.olr_scratch.pressure == 0);
    test_now += SAMPLE_NS;
    before = releases;
    d3d12_device_return_scratch_buffer(&device, 0, &incoming);
    assert(device.olr_scratch.pressure == 1);
    assert(pool->scratch_buffer_count == 2 && releases > before);
    assert(olr_scratch_retained_bytes(&device) <= 8 * MB);

    write_status(argv[1], "2\n", 0);
    test_now += SAMPLE_NS;
    d3d12_device_return_scratch_buffer(&device, 0, &incoming);
    assert(device.olr_scratch.pressure == 2);
    assert(pool->scratch_buffer_count <= 1);
    assert(olr_scratch_retained_bytes(&device) <= 4 * MB);

    write_status(argv[1], "3\n", 0);
    test_now += SAMPLE_NS;
    d3d12_device_return_scratch_buffer(&device, 0, &incoming);
    assert(device.olr_scratch.pressure == 3 && !olr_scratch_retained_bytes(&device));

    assert(d3d12_device_get_scratch_buffer(&device, 0, MB, 1, &buffer) == S_OK);
    assert(allocations == 1);
    d3d12_device_return_scratch_buffer(&device, 0, &buffer);
    assert(!olr_scratch_retained_bytes(&device));

    write_status(argv[1], "3\n", 30);
    assert(!olr_scratch_read_pressure(argv[1], &threshold));
    test_now += SAMPLE_NS;
    d3d12_device_return_scratch_buffer(&device, 0, &incoming);
    assert(device.olr_scratch.pressure == 0 && !device.olr_scratch.status_valid);
    assert(olr_scratch_retained_bytes(&device) == MB);
    write_status(argv[1], "3\r\n", 0);
    assert(!olr_scratch_read_pressure(argv[1], &threshold));
    write_status(argv[1], "3\n", -30);
    assert(!olr_scratch_read_pressure(argv[1], &threshold));
    assert(releases == device.olr_scratch.released);
    pthread_mutex_destroy(&device.mutex);
}
"""

with tempfile.TemporaryDirectory() as temp:
    path = Path(temp)
    (path / "pool.c").write_text(constants + "\n" + preamble + idle + init + test)
    binary = path / "pool"
    subprocess.run(
        ["cc", "-O1", "-g", "-no-pie", "-fsanitize=address,undefined", "-pthread",
         "-I", str(pressure_header.parent), str(path / "pool.c"), "-o", str(binary)],
        check=True,
    )
    status = str(path / "pressure.txt")
    env = os.environ.copy()
    env.update(OLR_SCRATCH_V2="1", OLR_SCRATCH_V2_FILE=status, OLR_GPU_MEMORY_POOL="0")
    for driver in ("0", "4"):
        subprocess.run([str(binary), status, driver], check=True, env=env, timeout=10)
    print("V2 scratch retention, tier transitions, and stale/malformed fallback: pass")

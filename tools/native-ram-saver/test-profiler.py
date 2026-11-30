#!/usr/bin/env python3
"""Test the production Vulkan allocation accounting helper independently of the driver."""

import subprocess
import sys
import tempfile
from pathlib import Path

source = Path(sys.argv[1])
memory = (source / "libs/vkd3d/memory.c").read_text()
private = (source / "libs/vkd3d/vkd3d_private.h").read_text()
profile_structs = private[private.index("struct vkd3d_memory_profile_heap"):private.index("void vkd3d_memory_profile_finish")]
profile_enum = memory[memory.index("enum vkd3d_memory_profile_event"):memory.index("static pthread_once_t olr_vkprofile_once")]
update = memory[memory.index("static bool vkd3d_memory_profile_update"):memory.index("static void vkd3d_memory_profile_sample")]
with tempfile.TemporaryDirectory() as temp:
    work = Path(temp)
    code = work / "vkprofile-test.c"
    code.write_text(r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
typedef uint64_t VkDeviceSize;
typedef int VkResult;
#define VK_MAX_MEMORY_HEAPS 16
""" + profile_structs + profile_enum + update + r"""
#define MIB (1024ull * 1024)
#define MS (1000000ull)

int main(void)
{
    struct vkd3d_memory_profile p = {0};
    struct vkd3d_memory_profile overflow = {0};

    assert(vkd3d_memory_profile_update(&p, VKD3D_MEMORY_PROFILE_ALLOCATE, 0, 256 * MIB, 0, 0));
    assert(!vkd3d_memory_profile_update(&p, VKD3D_MEMORY_PROFILE_ALLOCATE, 1, 64 * MIB, 0, 10 * MS));
    assert(!vkd3d_memory_profile_update(&p, VKD3D_MEMORY_PROFILE_FAIL, 1, 128 * MIB, -2, 100 * MS));
    assert(p.failures == 1 && p.last_error == -2 && p.current == 320 * MIB);
    assert(vkd3d_memory_profile_update(&p, VKD3D_MEMORY_PROFILE_ALLOCATE, 1, 192 * MIB, 0, 250 * MS));
    assert(p.peak == 512 * MIB && p.largest_allocation == 256 * MIB);
    assert(p.heaps[0].peak == 256 * MIB && p.heaps[1].peak == 256 * MIB);
    assert(p.heaps[1].live_count == 2 && p.samples == 2);
    assert(!vkd3d_memory_profile_update(&p, VKD3D_MEMORY_PROFILE_FREE, 1, 192 * MIB, 0, 500 * MS));
    assert(vkd3d_memory_profile_update(&p, VKD3D_MEMORY_PROFILE_FREE, 0, 256 * MIB, 0, 1250 * MS));
    assert(!vkd3d_memory_profile_update(&p, VKD3D_MEMORY_PROFILE_FREE, 0, 256 * MIB, 0, 1260 * MS));
    assert(p.mismatches == 1 && p.frees == 2 && p.current == 64 * MIB && p.peak == 512 * MIB);
    assert(!vkd3d_memory_profile_update(&p, VKD3D_MEMORY_PROFILE_FREE, 1, 64 * MIB, 0, 1270 * MS));
    assert(vkd3d_memory_profile_update(&p, VKD3D_MEMORY_PROFILE_FINISH, 0, 0, 0, 1280 * MS));
    assert(p.samples == 4 && p.allocations == p.frees && !p.current && p.peak == 512 * MIB);

    assert(vkd3d_memory_profile_update(&overflow, VKD3D_MEMORY_PROFILE_ALLOCATE, 0, UINT64_MAX, 0, 0));
    assert(!vkd3d_memory_profile_update(&overflow, VKD3D_MEMORY_PROFILE_ALLOCATE, 1, 1, 0, 1));
    assert(overflow.current == UINT64_MAX && overflow.mismatches == 1 && overflow.allocations == 1);
    puts("Vulkan profiler totals, peak, budget-query rate limits and teardown accounting passed");
    return 0;
}
""")
    binary = work / "test"
    subprocess.run(
        ["cc", "-std=c11", "-g", "-Wall", "-Wextra", "-Werror",
         "-fsanitize=address,undefined", "-no-pie", code, "-o", binary],
        check=True,
    )
    subprocess.run([binary], check=True)

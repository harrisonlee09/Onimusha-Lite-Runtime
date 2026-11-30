#!/usr/bin/env python3
"""Stress the exact gate and wrapper from patched state.c with host pthreads."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

source = Path(sys.argv[1]).read_text()
profile = "struct olr_pso_profile" in source
gate = source[source.index("static pthread_once_t olr_pso_once"):source.index("/* ID3D12RootSignature */")]
preamble = r"""
#include <assert.h>
#include <inttypes.h>
#include <time.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static void test_log(const char *format, ...) { (void)format; }
#define INFO(...) test_log(__VA_ARGS__)
#define VK_SUCCESS 0
typedef int VkResult, VkDevice, VkPipelineCache, VkPipeline;
typedef int VkGraphicsPipelineCreateInfo, VkComputePipelineCreateInfo, VkAllocationCallbacks;
typedef VkResult (*PFN_vkCreateGraphicsPipelines)(VkDevice, VkPipelineCache, uint32_t,
    const VkGraphicsPipelineCreateInfo *, const VkAllocationCallbacks *, VkPipeline *);
typedef VkResult (*PFN_vkCreateComputePipelines)(VkDevice, VkPipelineCache, uint32_t,
    const VkComputePipelineCreateInfo *, const VkAllocationCallbacks *, VkPipeline *);

static bool vkd3d_get_env_var(const char *name, char *out, size_t size)
{
    const char *value = getenv(name);
    if (!value || strlen(value) >= size) return false;
    strcpy(out, value);
    return true;
}
"""
if profile:
    preamble += r"""
#define OLR_TEST_PSO_PROFILE
static bool vkd3d_memory_profile_is_enabled(void)
{
    const char *value = getenv("OLR_VK_ALLOCATION_PROFILE");
    return value && !strcmp(value, "1");
}

static uint64_t vkd3d_get_current_time_ns(void)
{
    struct timespec t;
    assert(clock_gettime(CLOCK_MONOTONIC, &t) == 0);
    return t.tv_sec * 1000000000ull + t.tv_nsec;
}
"""
test = r"""
static pthread_barrier_t start;
static atomic_int active, peak;

static int mock_create(VkDevice device, VkPipelineCache cache, uint32_t count,
    const int *info, const VkAllocationCallbacks *callbacks, VkPipeline *pipeline)
{
    assert(device == 1 && cache == 2 && count == 1 && *info == 3 && !callbacks);
    int now = atomic_fetch_add(&active, 1) + 1;
    int max = atomic_load(&peak);
    while (now > max && !atomic_compare_exchange_weak(&peak, &max, now)) {}
    usleep(25000);
    atomic_fetch_sub(&active, 1);
    *pipeline = 5;
    return -8;
}

static void *worker(void *arg)
{
    int info = 3, pipeline = 0;
    pthread_barrier_wait(&start);
    if (arg)
        assert(olr_create_graphics_pipelines(mock_create, 1, 2, 1, &info, NULL, &pipeline) == -8);
    else
        assert(olr_create_compute_pipelines(mock_create, 1, 2, 1, &info, NULL, &pipeline) == -8);
    assert(pipeline == 5);
    return NULL;
}

int main(int argc, char **argv)
{
    pthread_t threads[8];
    assert(argc == 2);
    assert(pthread_barrier_init(&start, NULL, 8) == 0);
    for (int i = 0; i < 8; ++i)
        assert(pthread_create(&threads[i], NULL, worker, i % 2 ? threads : NULL) == 0);
    for (int i = 0; i < 8; ++i)
        assert(pthread_join(threads[i], NULL) == 0);
    int want = atoi(argv[1]);
    int observed = atomic_load(&peak);
    assert(!atomic_load(&active));
    assert(want ? observed == want : observed > 4);
#ifdef OLR_TEST_PSO_PROFILE
    if (vkd3d_memory_profile_is_enabled())
    {
        assert(olr_pso_profile.graphics == 4 && olr_pso_profile.compute == 4);
        assert(olr_pso_profile.non_success == 8 && olr_pso_profile.active == 0);
        if (want)
            assert(olr_pso_profile.peak <= (unsigned int)want);
        assert(olr_pso_profile.peak > 0);
        assert(olr_pso_profile.call_ns_total >= olr_pso_profile.call_ns_max);
        assert(olr_pso_profile.call_ns_max > 0);
    }
    else
        assert(!olr_pso_profile.samples && !olr_pso_profile.active);
#endif
    pthread_barrier_destroy(&start);
}
"""

with tempfile.TemporaryDirectory() as temp:
    path = Path(temp)
    (path / "gate.c").write_text(preamble + gate + test)
    binary = path / "gate"
    subprocess.run(
        ["cc", "-O1", "-g", "-no-pie", "-fsanitize=address,undefined", "-pthread", str(path / "gate.c"), "-o", str(binary)],
        check=True,
    )
    for setting, expected in [(None, "0"), ("1", "1"), ("2", "2"), ("4", "4"), ("3", "0")]:
        env = os.environ.copy()
        env.pop("OLR_VKD3D_PSO_SLOTS", None)
        if setting is not None:
            env["OLR_VKD3D_PSO_SLOTS"] = setting
        for profile_setting in ("0", "1") if profile else ("0",):
            env["OLR_VK_ALLOCATION_PROFILE"] = profile_setting
            subprocess.run([str(binary), expected], check=True, env=env, timeout=10)
            print(f"{setting or 'Auto'}: pass (profiler={profile_setting})")

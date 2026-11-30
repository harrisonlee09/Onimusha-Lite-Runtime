#!/usr/bin/env python3
"""Exercise the patched file-backed cache helpers with host Linux and forced ENOSPC-like failure."""

import subprocess
import sys
import tempfile
from pathlib import Path

source = Path(sys.argv[1])
cache = (source / "libs/vkd3d/cache.c").read_text()
file_utils = (source / "libs/vkd3d-common/file_utils.c").read_text()
spill_helpers = cache[cache.index("struct vkd3d_cached_pipeline_data"):cache.index("/* The stream format")]
map_helper = file_utils[file_utils.index("bool vkd3d_file_map_spill_read_only"):]
unmap_helper = file_utils[file_utils.index("void vkd3d_file_unmap"):file_utils.index("bool vkd3d_file_map_read_only")]
with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    code = work / "fileback-test.c"
    code.write_text(r"""
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <pthread.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <unistd.h>

#define VKD3D_PATH_MAX PATH_MAX
#define WARN(...) fprintf(stderr, __VA_ARGS__)
struct hash_map_entry { uint32_t flags; };
struct vkd3d_cached_pipeline_key { uint64_t key; };
struct vkd3d_memory_mapped_file { void *mapped; size_t mapped_size; };
struct cache_listener { char write_path[PATH_MAX]; };
struct d3d12_pipeline_library { struct cache_listener *disk_cache_listener; };

static unsigned int free_calls;
static void vkd3d_free(void *p)
{
    ++free_calls;
    free(p);
}

static bool vkd3d_get_env_var(const char *name, char *value, size_t size)
{
    const char *env = getenv(name);
    return env && snprintf(value, size, "%s", env) < (int)size;
}
""" + unmap_helper + map_helper + spill_helpers + r"""
static void check_no_spills(const char *dir)
{
    struct dirent *entry;
    DIR *opened = opendir(dir);
    assert(opened);
    while ((entry = readdir(opened)))
        assert(!strstr(entry->d_name, ".olr-spill-"));
    closedir(opened);
}

int main(int argc, char **argv)
{
    unsigned char *bytes = malloc(OLR_SPILL_MIN_BYTES);
    struct vkd3d_cached_pipeline_data data = {bytes, OLR_SPILL_MIN_BYTES, 1, NULL};
    struct cache_listener listener;
    struct d3d12_pipeline_library library = {&listener};
    struct rlimit original, small = {1024, 1024};
    unsigned int i, spills = 0;

    assert(argc == 3 && bytes);
    memset(bytes, 0x5a, data.blob_length);
    assert(snprintf(listener.write_path, sizeof(listener.write_path), "%s/cache.write", argv[1])
            < (int)sizeof(listener.write_path));

    if (!strcmp(argv[2], "failure"))
    {
        assert(signal(SIGXFSZ, SIG_IGN) != SIG_ERR);
        assert(getrlimit(RLIMIT_FSIZE, &original) == 0);
        small.rlim_max = original.rlim_max;
        assert(setrlimit(RLIMIT_FSIZE, &small) == 0);
    }

    olr_fileback_spill_blob(&library, &data);
    if (!strcmp(argv[2], "mapped"))
    {
        assert(data.blob != bytes && data.is_new == 2 && free_calls == 1);
        assert(olr_fileback_count == 1 && olr_fileback_bytes == data.blob_length);
        assert(!olr_fileback_failed);
        spills = 1;
    }
    else
    {
        assert(data.blob == bytes && data.is_new == 1 && free_calls == 0);
        assert(olr_fileback_failed == !strcmp(argv[2], "failure"));
    }

    for (i = 0; i < data.blob_length; ++i)
        assert(((const unsigned char *)data.blob)[i] == 0x5a);
    check_no_spills(argv[1]);
    vkd3d_pipeline_cache_release_owned_blob(&data);
    assert(!olr_fileback_count && !olr_fileback_bytes && free_calls == 1);
    printf("fileback %s: %u mappings, data and cleanup verified\n", argv[2], spills);
    return 0;
}
""")
    subprocess.run(
        ["cc", "-std=c11", "-D_GNU_SOURCE", "-g", "-Wall", "-Wextra", "-Werror",
         "-fsanitize=address,undefined", "-no-pie", "-pthread", code, "-o", work / "test"],
        check=True,
    )
    for mode in ("disabled", "mapped", "failure"):
        subprocess.run(
            ["env", f"OLR_FILEBACK={int(mode != 'disabled')}", work / "test", work, mode],
            check=True,
        )

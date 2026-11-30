#!/usr/bin/env python3
"""Record bounded, independent memory scopes from the current Linux/Android namespace."""
import argparse
import itertools
import json
import os
from pathlib import Path
import re
import time
import tempfile

GROUPS = ("steamwebhelper", "steam", "fex", "wine", "gamescope", "launcher")


def read(path, limit=65536):
    try:
        with path.open() as stream:
            return stream.read(limit)
    except (OSError, UnicodeError):
        return ""


def numbers(raw):
    return {key: int(value) for key, value in re.findall(r"^(\w+):\s+(\d+)(?:\s+kB)?$", raw, re.M)}


def first_number(raw):
    value = raw.split(maxsplit=1)
    return int(value[0]) if value and value[0].isdigit() else None


def snapshot(proc, sys):
    mem = numbers(read(proc / "meminfo"))
    counters = {key: mem.get(key) for key in ("MemAvailable", "MemFree", "SwapTotal", "SwapFree")}
    pressure = {}
    for line in read(proc / "pressure/memory").splitlines():
        fields = line.split()
        if fields and fields[0] in ("some", "full"):
            pressure[fields[0]] = dict(item.split("=", 1) for item in fields[1:] if "=" in item)

    zram = {}
    for path in sorted((sys / "block").glob("zram[0-9]*")):
        mm = read(path / "mm_stat").split()
        zram[path.name] = int(mm[2]) if len(mm) >= 3 and mm[2].isdigit() else None
    dmabuf = 0
    count = 0
    dma_paths = (sys / "kernel/dmabuf/buffers").glob("[0-9]*")
    for inode in itertools.islice(dma_paths, 4096):
        size = first_number(read(inode / "size"))
        if size is not None:
            dmabuf += size
            count += 1
    return {
        "system_kib": counters,
        "psi": pressure,
        "zram_resident_bytes_by_device": zram,
        "kgsl_device_bytes": first_number(read(sys / "class/kgsl/kgsl/page_alloc")),
        "dmabuf_visible_bytes": dmabuf if count else None,
        "dmabuf_visible_inodes": count,
        "dmabuf_scan_truncated": next(dma_paths, None) is not None,
    }


def process_group(comm):
    name = comm.lower()
    if name.startswith("com.droiddeck"):
        return "launcher"
    if name.startswith(("fex", "wine")):
        return "fex" if name.startswith("fex") else "wine"
    return name if name in GROUPS else None


def processes(proc, deadline):
    sample = {}
    for path in sorted(proc.glob("[0-9]*")):
        if time.monotonic() >= deadline:
            return sample, True
        comm = read(path / "comm", 256).strip()
        group = process_group(comm)
        if group is None:
            try:
                group = process_group(Path(os.readlink(path / "exe")).name)
            except OSError:
                pass
        if group is None:
            continue
        fields = numbers(read(path / "smaps_rollup", 8192))
        rss = fields.get("Rss")
        if rss is None:
            rss = numbers(read(path / "status", 8192)).get("VmRSS")
        sample[path.name] = {
            "group": group,
            "rss_kib": rss,
            "pss_kib": fields.get("Pss"),
            "swap_pss_kib": fields.get("SwapPss"),
        }
    return sample, False


class Pressure:
    def __init__(self, thresholds=(2500, 1800, 1200)):
        self.thresholds = thresholds
        self.level = 0
        self.recover_at = None
        self.previous = None

    def update(self, sample, now):
        available = sample["system_kib"]["MemAvailable"]
        if available is None:
            self.previous = None
            self.recover_at = None
            return None
        available /= 1024
        target = sum(available <= limit for limit in self.thresholds)
        # Escalate on independently observable pressure without counting
        # KGSL, zram, and free system pages as additive inventories.
        full = sample["psi"].get("full", {}).get("avg10")
        stalled = full is not None and float(full) >= 2
        gpu = sample["kgsl_device_bytes"]
        zram = sum(value for value in sample["zram_resident_bytes_by_device"].values() if value is not None)
        if self.previous is not None:
            then, old_gpu, old_zram = self.previous
            span = now - then
            gpu_burst = gpu is not None and old_gpu is not None and gpu - old_gpu >= span * (128 << 20)
            swap_burst = zram - old_zram >= span * (64 << 20)
            if available <= self.thresholds[0] + 256 and (gpu_burst or stalled and swap_burst):
                target = min(target + 1, 3)
        self.previous = (now, gpu, zram)
        if target >= self.level:
            self.level = target
            self.recover_at = None
        elif available > self.thresholds[self.level - 1] + 192:
            if self.recover_at is None:
                self.recover_at = now + 5
            elif now >= self.recover_at:
                self.level -= 1
                self.recover_at = None
        else:
            self.recover_at = None
        return self.level


def publish_pressure(path, level):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(f"{level}\n")
            stream.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--interval", type=float, default=1)
    parser.add_argument("--samples", type=int, default=900)
    parser.add_argument("--pressure-file", type=Path, help="write a 0–3 level to a dedicated new file for Scratch V2")
    parser.add_argument("--thresholds", type=int, nargs=3, default=(2500, 1800, 1200),
                        metavar=("PRESSURE", "HIGH", "CRITICAL"), help="three MemAvailable thresholds in MiB")
    args = parser.parse_args()
    a, b, c = args.thresholds
    if not 0 < c < b < a:
        parser.error("thresholds must be positive and strictly descending")
    if args.pressure_file and (args.pressure_file.exists() or args.pressure_file.is_symlink() or
                               args.pressure_file.resolve() == args.output.resolve()):
        parser.error("pressure file must be a separate unused path")
    policy = Pressure(args.thresholds)
    if not 0.25 <= args.interval <= 10 or not 1 <= args.samples <= 3600:
        parser.error("interval must be 0.25–10 seconds and samples 1–3600")
    try:
        with args.output.open("x", buffering=1) as log:
            start = time.monotonic()
            next_pss = start
            for seq in range(args.samples):
                now = time.monotonic()
                item = snapshot(Path("/proc"), Path("/sys"))
                item["elapsed_ms"] = round((now - start) * 1000)
                item["wall_ns"] = time.time_ns()
                if args.pressure_file:
                    level = policy.update(item, now)
                    if level is not None:
                        publish_pressure(args.pressure_file, level)
                    item["scratch_pressure_level"] = level
                if now >= next_pss:
                    item["processes"], item["process_scan_truncated"] = processes(Path("/proc"), now + 0.15)
                    next_pss = now + 4
                log.write(json.dumps(item, separators=(",", ":")) + "\n")
                if seq % max(1, round(5 / args.interval)) == 0:
                    os.fsync(log.fileno())
                if seq + 1 < args.samples:
                    time.sleep(max(0, args.interval - (time.monotonic() - now)))
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
import importlib.util
from pathlib import Path
import tempfile
import time
import unittest

spec = importlib.util.spec_from_file_location("memory_profiler", Path(__file__).with_name("memory-profiler.py"))
memory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(memory)


class MemoryProfilerTest(unittest.TestCase):
    def test_scopes_and_unavailable_values(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)

            def write(name, value):
                p = path / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(value)

            write("proc/meminfo", "MemAvailable: 2048000 kB\nMemFree: 1024 kB\n")
            write("proc/pressure/memory", "full avg10=2.50 avg60=0.00 total=12\n")
            write("proc/32/comm", "FEXInterpreter\n")
            write("proc/32/smaps_rollup", "Rss: 200 kB\nPss: 100 kB\nSwapPss: 15 kB\n")
            write("sys/block/zram0/mm_stat", "900 300 500 0 0\n")
            write("sys/kernel/dmabuf/buffers/42/size", "2048\n")
            data = memory.snapshot(path / "proc", path / "sys")
            self.assertEqual(data["system_kib"]["MemAvailable"], 2048000)
            self.assertIsNone(data["system_kib"]["SwapFree"])
            self.assertIsNone(data["kgsl_device_bytes"])
            self.assertEqual(data["zram_resident_bytes_by_device"], {"zram0": 500})
            self.assertEqual(data["dmabuf_visible_bytes"], 2048)
            procs, truncated = memory.processes(path / "proc", time.monotonic() + 1)
            self.assertFalse(truncated)
            self.assertEqual(procs["32"], {"group": "fex", "rss_kib": 200, "pss_kib": 100, "swap_pss_kib": 15})

    def test_pressure_hysteresis_and_burst(self):
        policy = memory.Pressure()

        def sample(available, gpu, t):
            return policy.update({
                "system_kib": {"MemAvailable": available * 1024},
                "psi": {}, "kgsl_device_bytes": gpu, "zram_resident_bytes_by_device": {},
            }, t)

        self.assertEqual(sample(2700, 0, 0), 0)
        self.assertEqual(sample(2600, 256 << 20, 1), 1)
        self.assertEqual(sample(1110, 256 << 20, 2), 3)
        self.assertEqual(sample(1350, 256 << 20, 3), 3)
        self.assertEqual(sample(3000, 256 << 20, 4), 3)
        self.assertEqual(sample(3000, 256 << 20, 8), 3)
        self.assertEqual(sample(3000, 256 << 20, 9), 2)

    def test_atomic_status(self):
        with tempfile.TemporaryDirectory() as root:
            status = Path(root) / "pressure"
            memory.publish_pressure(status, 1)
            memory.publish_pressure(status, 3)
            self.assertEqual(status.read_bytes(), b"3\n")
            self.assertEqual(list(Path(root).iterdir()), [status])


if __name__ == "__main__":
    unittest.main()

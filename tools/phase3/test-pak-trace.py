#!/usr/bin/env python3
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).with_name("pak-trace.py")
SPEC = importlib.util.spec_from_file_location("pak_trace", TOOL)
PAK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PAK)


def fixture(path, value=b"abcdefgh", flags=0):
    offset = PAK.INDEX_HEADER.size + PAK.INDEX_ENTRY.size
    path.write_bytes(
        PAK.INDEX_HEADER.pack(0x414B504B, 4, 0, flags, 1, 0)
        + PAK.INDEX_ENTRY.pack(14, offset, len(value), len(value), 0, 0)
        + value
    )
    return offset


class PakTraceTests(unittest.TestCase):
    def test_open_and_mapping_do_not_imply_payload_read(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            stock = root / "re_chunk_000.pak.patch_001.pak"
            patch = root / "re_chunk_000.pak.patch_002.pak"
            offset = fixture(stock)
            fixture(patch)
            raw, sanitized = root / "raw", root / "trace"
            raw.write_text(
                f'901 11.01 openat(AT_FDCWD, "{stock}", O_RDONLY) = 4<{stock}>\n'
                f'901 11.02 openat(AT_FDCWD, "{patch}", O_RDONLY) = 5<{patch}>\n'
                f'901 11.03 pread64(4<{stock}>, ""..., 16, 0) = 16\n'
                f'901 11.04 mmap(NULL, 72, PROT_READ, MAP_PRIVATE, 4<{stock}>, 0) = 0xc123\n'
                f'902 11.05 pread64(5<{patch}>, ""..., 4, {offset} <unfinished ...>\n'
                f'902 11.06 <... pread64 resumed>) = 4\n'
                f'903 11.07 pread64(5<{patch}>, ""..., 4, {offset + 4}) = 4\n'
                f'903 11.08 preadv2(5<{patch}>, [...], 2, -1, 0) = 2\n'
                f'903 11.09 read(5<{patch}>, ""..., 2) = 2\n'
                '903 11.10 read(6</home/private/player>, "private", 7) = 7\n',
                encoding="utf8",
            )
            paths = {"stock": stock, "otrs": patch}
            PAK.sanitize(raw, sanitized, paths)
            report = PAK.analyze(sanitized, paths)["archives"]
            self.assertEqual(report["stock"]["positioned_index_reads"], 1)
            self.assertEqual(report["stock"]["entry_coverage"], {"full_mapped_only_address_range": 1})
            self.assertEqual(report["otrs"]["entry_coverage"], {"full_positioned_payload": 1})
            self.assertEqual(report["otrs"]["sequential_reads"], 2)
            self.assertEqual(report["otrs"]["overlap_samples"][0]["entry_hash"], "000000000000000e")
            self.assertNotIn("private", sanitized.read_text())
            with self.assertRaises(FileExistsError):
                PAK.sanitize(raw, sanitized, paths)

    def test_mip_fingerprint_ignores_row_padding(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            patch = root / "re_chunk_000.pak.patch_002.pak"
            draw = root / "draw.raw"
            header = bytearray(40)
            PAK.struct.pack_into("<IIhhhBBI", header, 0, 0x00584554, 251111100, 4, 8, 1, 1, 16, 71)
            raw = b"abcdefgh" + b"ijklmnop"
            fixture(patch, header + PAK.struct.pack("<qii", 56, 16, 32)
                    + raw[:8] + b"unused  " + raw[8:] + b"padding ")
            draw.write_bytes(raw)
            command = [
                sys.executable, str(TOOL), "compare-mip", "--pak", str(patch),
                "--entry-hash", "000000000000000e", "--draw-mip", str(draw),
                "--draw-descriptor", "4x8:71",
            ]
            report = PAK.json.loads(subprocess.check_output(command, text=True))
            self.assertTrue(report["matches_captured_resource"])
            draw.write_bytes(b"x" * len(raw))
            self.assertEqual(subprocess.run(command, capture_output=True, check=False).returncode, 1)

    def test_unsupported_index_is_explicit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            stock = root / "re_chunk_000.pak.patch_001.pak"
            fixture(stock, flags=8)
            trace = root / "trace"
            trace.touch()
            report = PAK.analyze(trace, {"stock": stock})["archives"]["stock"]
            self.assertIn("plain", report["index_unavailable"])

    @unittest.skipUnless(os.environ.get("OLR_TEST_STRACE"), "set OLR_TEST_STRACE to run native syscall smoke test")
    def test_native_capture(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            patch = root / "re_chunk_000.pak.patch_002.pak"
            offset = fixture(patch)
            events = root / "events"
            subprocess.run([
                sys.executable, str(TOOL), "capture", "--output", str(events),
                "--archive", f"otrs={patch}", "--limit", "50", "--", sys.executable,
                "-c", "import os,sys; fd=os.open(sys.argv[1], os.O_RDONLY); os.pread(fd,8,int(sys.argv[2])); os.close(fd)",
                str(patch), str(offset),
            ], check=True, timeout=15)
            report = PAK.analyze(events, {"otrs": patch})["archives"]["otrs"]
            self.assertEqual(report["opens"], 1)
            self.assertEqual(report["entry_coverage"], {"full_positioned_payload": 1})


if __name__ == "__main__":
    unittest.main()

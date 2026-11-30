#!/usr/bin/env python3
"""Collect bounded PAK syscall evidence and compare positional reads with PAK v4 entries."""
import argparse
from bisect import bisect_right
from collections import Counter
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

MAX_EVENTS = 50_000
MAX_LINE = 8192
MAX_ENTRIES = 100_000
STATUSES = ("open", "positioned-read", "sequential-read", "mmap", "open-failed")
CALLS = "open,openat,openat2,read,readv,pread64,preadv,preadv2,mmap"
CALL = re.compile(r"^(?:(?:\[pid\s+(\d+)\]|(\d+))\s+)?(\d+\.\d+)\s+(.+)$")
RETURN = re.compile(r"^(open|openat|openat2|read|readv|pread64|preadv|preadv2|mmap)\((.+)\)\s*=\s*(0x[0-9a-f]+|-?\d+)")
RESUMED = re.compile(r"^<\.\.\. (\w+) resumed>(.*)$")
DESCRIPTOR = re.compile(r"\d+<([^>]+)>")
NAMED_PAK = re.compile(r"\bre_chunk_000\.pak(?:\.patch_\d{3}\.pak)?\b")
INDEX_HEADER = struct.Struct("<IBBhII")
INDEX_ENTRY = struct.Struct("<QqqqQQ")


def archives(values):
    if not 1 <= len(values) <= 4:
        raise ValueError("specify one to four archives")
    result = {}
    for value in values:
        label, split, name = value.partition("=")
        if not split or not re.fullmatch(r"[a-zA-Z0-9_]{1,40}", label) or label in result:
            raise ValueError("expected unique --archive LABEL=/absolute/path")
        path = Path(name).resolve(strict=True)
        if not path.is_file() or not NAMED_PAK.fullmatch(path.name):
            raise ValueError("archive must be a regular re_chunk_000.pak or its numbered patch")
        if any(ch in str(path) for ch in '<>\n\r"\\'):
            raise ValueError("unsupported archive path characters")
        if path in result.values():
            raise ValueError("an archive was specified twice")
        result[label] = path
    return result


def read_lines(path):
    with open(path, "rb") as stream:
        while raw := stream.readline(MAX_LINE + 1):
            if len(raw) > MAX_LINE:
                raise ValueError("trace line exceeds limit")
            yield raw.decode("utf-8", errors="replace")


def parse_trace(path, paths):
    names = {str(value): label for label, value in paths.items()}
    unfinished = {}
    lines = 0
    for line in read_lines(path):
        lines += 1
        if lines > MAX_EVENTS * 2 + 4096:
            raise ValueError("strace input exceeds the maximum record count")
        match = CALL.match(line)
        if not match:
            continue
        pid, plain_pid, when, syscall = match.groups()
        thread = pid or plain_pid or ""
        if syscall.endswith("<unfinished ...>"):
            if len(unfinished) >= 512 and thread not in unfinished:
                continue
            unfinished[thread] = syscall.removesuffix("<unfinished ...>")
            continue
        resume = RESUMED.match(syscall)
        if resume:
            head = unfinished.pop(thread, "")
            if not head.startswith(resume[1] + "("):
                continue
            syscall = head + resume[2]
        match = RETURN.match(syscall)
        if not match:
            continue
        name, args, raw_result = match.groups()
        # The mmap return can be a successful address or the usual -1 on error.
        result = int(raw_result, 16 if raw_result.startswith("0x") else 10)
        descriptors = DESCRIPTOR.findall(syscall if name.startswith("open") else args)
        if name.startswith("open"):
            label = next((names[item] for item in reversed(descriptors) if item in names), None)
            if label is None and result < 0:
                label = next((entry for item, entry in names.items() if f'"{item}"' in args), None)
            if label is not None:
                yield {"time": when, "archive": label, "event": "open" if result >= 0 else "open-failed"}
            continue
        label = next((names[item] for item in descriptors if item in names), None)
        if label is None or result < 0:
            continue
        event = {"time": when, "archive": label}
        if name == "mmap":
            offset = re.search(r",\s*(0x[0-9a-f]+|\d+)\s*$", args)
            length = re.match(r"[^,]+,\s*(\d+),", args)
            if offset and length:
                yield dict(event, event="mmap", offset=int(offset[1], 0), size=int(length[1]))
        elif result:
            suffix = r",\s*[^,]+" if name == "preadv2" else ""
            offset = (re.search(r",\s*(\d+)" + suffix + r"\s*$", args)
                      if name.startswith("pread") else None)
            if offset:
                yield dict(event, event="positioned-read", offset=int(offset[1]), size=result)
            else:
                yield dict(event, event="sequential-read", size=result)


@contextmanager
def exclusive_output(path):
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        yield stream


def sanitize(raw, output, paths):
    with exclusive_output(output) as stream:
        for count, event in enumerate(parse_trace(raw, paths), 1):
            if count > MAX_EVENTS:
                raise ValueError("trace event count exceeds limit")
            stream.write(json.dumps(event, separators=(",", ":")) + "\n")


def capture(options, parser):
    if not 1 <= options.limit <= MAX_EVENTS:
        parser.error(f"--limit must be between 1 and {MAX_EVENTS}")
    command = options.command
    if command and command[0] == "--":
        command = command[1:]
    if (options.pid is None) == (not command) or (options.pid is not None and options.pid <= 0):
        parser.error("supply either --pid PID or -- COMMAND ARGUMENTS")
    if options.output.exists() or options.output.is_symlink():
        parser.error("--output already exists")
    paths = archives(options.archive)
    arguments = [
        "strace", "-f", "-qq", "-ttt", "-yy", "-s", "0",
        "-e", "trace=" + CALLS, f"--syscall-limit={options.limit}",
    ]
    for path in paths.values():
        arguments += ["-P", str(path)]
    temporary = options.raw is None
    if temporary:
        descriptor, raw = tempfile.mkstemp(prefix="olr-pak-trace-", suffix=".log")
        os.close(descriptor)
        raw = Path(raw)
    else:
        raw = options.raw
        with exclusive_output(raw):
            pass
    args = arguments + ["-o", str(raw)]
    args += ["-p", str(options.pid)] if options.pid is not None else ["--", *command]
    status = 130
    try:
        try:
            status = subprocess.run(args, check=False).returncode
        except KeyboardInterrupt:
            pass
        sanitize(raw, options.output, paths)
    finally:
        if temporary:
            raw.unlink(missing_ok=True)
    return status


class Ranges:
    def __init__(self, offsets_and_sizes):
        self.ranges = []
        for start, end in sorted((start, start + size) for start, size in offsets_and_sizes):
            if self.ranges and self.ranges[-1][1] >= start:
                lo, hi = self.ranges[-1]
                self.ranges[-1] = (lo, max(hi, end))
            else:
                self.ranges.append((start, end))
        self.ends = [end for _, end in self.ranges]

    def coverage(self, start, size):
        end = start + size
        i = bisect_right(self.ends, start)
        if i == len(self.ranges) or self.ranges[i][0] >= end:
            return None
        lo, hi = self.ranges[i]
        return "full" if lo <= start and hi >= end else "partial"


def index(path):
    size = path.stat().st_size
    with path.open("rb") as stream:
        magic, version, minor, flags, count, _ = INDEX_HEADER.unpack(stream.read(INDEX_HEADER.size))
        if magic != 0x414B504B or version != 4 or minor > 2 or flags != 0:
            raise ValueError("only PAK v4 with a plain, unremapped main index is supported")
        payload_start = INDEX_HEADER.size + count * INDEX_ENTRY.size
        if count > MAX_ENTRIES or payload_start > size:
            raise ValueError("index exceeds configured bound or file size")
        entries = []
        seen = set()
        for _ in range(count):
            key, offset, length, decoded, attrs, _ = INDEX_ENTRY.unpack(stream.read(INDEX_ENTRY.size))
            if not length:
                continue
            if offset < payload_start or length < 0 or length > size - offset:
                raise ValueError("entry extent is outside the PAK file")
            if attrs & 0x0FFF0000:
                raise ValueError("encrypted and chunk-backed entries are unsupported")
            if key in seen:
                raise ValueError("duplicate entry hash")
            seen.add(key)
            entries.append((f"{key:016x}", offset, length, decoded, attrs))
        return payload_start, entries


def analyze(input_path, paths):
    summary = {
        label: {"opens": 0, "open_failures": 0, "first_open_time": None, "positioned_reads": 0,
                "positioned_bytes": 0, "positioned_index_reads": 0, "sequential_reads": 0,
                "sequential_bytes": 0, "mappings": 0, "sample": [], "overlap_samples": []}
        for label in paths
    }
    ranges = {label: {"positioned-read": [], "mmap": []} for label in paths}
    trace_reads = {label: [] for label in paths}
    for number, line in enumerate(read_lines(input_path), 1):
        if number > MAX_EVENTS:
            raise ValueError("sanitized trace exceeds the event limit")
        event = json.loads(line)
        kind, label = event["event"], event["archive"]
        if kind not in STATUSES or label not in summary:
            raise ValueError("unexpected trace event")
        stats = summary[label]
        if kind in ("open", "open-failed"):
            stats["open_failures" if kind == "open-failed" else "opens"] += 1
            if kind == "open" and stats["first_open_time"] is None:
                stats["first_open_time"] = event["time"]
            continue
        size = event["size"]
        if not isinstance(size, int) or size < 1 or size >= 1 << 63:
            raise ValueError("invalid size in trace")
        if kind == "mmap":
            stats["mappings"] += 1
        elif kind == "sequential-read":
            stats["sequential_reads"] += 1
            stats["sequential_bytes"] += size
        else:
            stats["positioned_reads"] += 1
            stats["positioned_bytes"] += size
            trace_reads[label].append((event["offset"], size))
        if kind in ranges[label]:
            offset = event["offset"]
            if not isinstance(offset, int) or offset < 0 or offset >= 1 << 63:
                raise ValueError("invalid offset in trace")
            ranges[label][kind].append((offset, size))

    entry_evidence = {}
    for label, path in paths.items():
        stats = summary[label]
        reads = Ranges(ranges[label]["positioned-read"])
        maps = Ranges(ranges[label]["mmap"])
        counts = Counter()
        samples = {}
        try:
            header_end, entries = index(path)
            stats["positioned_index_reads"] = sum(offset < header_end for offset, _ in trace_reads[label])
            for key, offset, length, _, _ in entries:
                coverage = reads.coverage(offset, length)
                mapped = maps.coverage(offset, length)
                if coverage:
                    counts[coverage + "_positioned_payload"] += 1
                if mapped:
                    counts[mapped + "_mapped_only_address_range"] += 1
                samples[key] = coverage
                if (coverage or mapped) and len(stats["sample"]) < 24:
                    stats["sample"].append({"entry_hash": key, "read_coverage": coverage, "map_coverage": mapped})
            stats["entry_coverage"] = dict(counts)
            stats["indexed_entries"] = len(entries)
            entry_evidence[label] = samples
        except (ValueError, struct.error, OSError) as error:
            stats["index_unavailable"] = str(error)

    for label, entries in entry_evidence.items():
        for other, other_entries in entry_evidence.items():
            if label == other:
                continue
            count = Counter()
            stats = summary[label]
            for key, coverage in entries.items():
                if key not in other_entries:
                    continue
                count["overlapping_entries"] += 1
                if coverage:
                    count["this_read"] += 1
                if other_entries[key]:
                    count["other_read"] += 1
                if coverage and not other_entries[key] and len(stats["overlap_samples"]) < 24:
                    stats["overlap_samples"].append({"entry_hash": key, "other": other, "read_coverage": coverage})
            if count:
                stats.setdefault("comparison", {})[other] = dict(count)
    return {
        "archives": summary,
        "interpretation": [
            "Open order confirms access, not override precedence.",
            "Sequential reads are counted without offsets because shared descriptors can interleave.",
            "A mapping only establishes address space. It does not show page faults or resource use.",
            "Positioned reads covering a PAK payload establish I/O for the entry, not unpacking or rendering.",
            "Overlap samples identify read candidates for a controlled texture/renderer check.",
        ],
    }



def fingerprint(path, entry_hash):
    _, entries = index(path)
    if not re.fullmatch(r"[a-fA-F0-9]{16}", entry_hash):
        raise ValueError("entry hash must have 16 hexadecimal digits")
    matching = next((entry for entry in entries if entry[0] == entry_hash.lower()), None)
    if matching is None:
        raise ValueError("entry hash not found")
    _, start, size, decoded, attrs = matching
    if attrs & 0xf or decoded != size or size < 56 or size > 128 * 1024 * 1024:
        raise ValueError("expected an uncompressed OTRS TEX entry")
    with path.open("rb") as stream:
        stream.seek(start)
        header = stream.read(40)
        magic, version, width, height, depth, images, table, fmt = struct.unpack_from("<IIhhhBBI", header)
        cube = struct.unpack_from("<I", header, 24)[0]
        if (magic, version, depth, images, cube) != (0x00584554, 251111100, 1, 1, 0) or width <= 0 or height <= 0:
            raise ValueError("expected a single 2D Onimusha Modern TEX")
        if fmt in (71, 72, 80, 81):
            block = 8
        elif fmt in (74, 75, 77, 78, 83, 84, 95, 96, 98, 99):
            block = 16
        else:
            raise ValueError("unsupported BC format")
        offset, pitch, mip_size = struct.unpack("<qii", stream.read(16))
        row_bytes = ((width + 3) // 4) * block
        rows = (height + 3) // 4
        if (table < 16 or table % 16 or offset != 40 + table
                or pitch < row_bytes or pitch % block or pitch * rows != mip_size or offset + mip_size > size):
            raise ValueError("unexpected top-mip layout")
        digest = hashlib.sha256()
        for row in range(rows):
            stream.seek(start + offset + row * pitch)
            data = stream.read(row_bytes)
            if len(data) != row_bytes:
                raise ValueError("short mip row")
            digest.update(data)
    return {
        "entry_hash": entry_hash.lower(), "width": width, "height": height, "dxgi_format": fmt,
        "top_mip_bytes": rows * row_bytes, "top_mip_sha256": digest.hexdigest(),
    }


def compare_mip(options):
    path = Path(options.pak)
    report = fingerprint(path, options.entry_hash)
    if options.draw_mip is None:
        if options.draw_descriptor is not None:
            raise ValueError("--draw-descriptor requires --draw-mip")
    else:
        expected = f"{report['width']}x{report['height']}:{report['dxgi_format']}"
        if options.draw_descriptor is None:
            raise ValueError("--draw-mip requires --draw-descriptor WxH:DXGI")
        with options.draw_mip.open("rb") as stream:
            match = (options.draw_descriptor == expected and
                     os.fstat(stream.fileno()).st_size == report["top_mip_bytes"] and
                     hashlib.file_digest(stream, "sha256").hexdigest() == report["top_mip_sha256"])
        report["matches_captured_resource"] = match
        report["interpretation"] = (
            "Resource evidence requires independently captured tightly packed raw BC data from the image "
            "bound in the Onimusha draw; a match alone does not prove archive causality."
        )
        print(json.dumps(report, indent=2))
        return 0 if match else 1
    print(json.dumps(report, indent=2))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("capture", "sanitize", "analyze"):
        command = actions.add_parser(action)
        command.add_argument("--archive", action="append", required=True, metavar="LABEL=PAK")
        if action != "capture":
            command.add_argument("--input", type=Path, required=True)
        if action != "analyze":
            command.add_argument("--output", type=Path, required=True)
        if action == "capture":
            command.add_argument("--limit", type=int, default=10_000)
            command.add_argument("--raw", type=Path, help="retain private raw trace for LMKD recovery")
            command.add_argument("--pid", type=int)
            command.add_argument("command", nargs=argparse.REMAINDER)
    comparison = actions.add_parser("compare-mip")
    comparison.add_argument("--pak", required=True, type=Path)
    comparison.add_argument("--entry-hash", required=True)
    comparison.add_argument("--draw-mip", type=Path)
    comparison.add_argument("--draw-descriptor", metavar="WIDTHxHEIGHT:DXGI")
    options = parser.parse_args()
    try:
        if options.action == "compare-mip":
            return compare_mip(options)
        if options.action == "capture":
            return capture(options, parser)
        paths = archives(options.archive)
        if options.action == "sanitize":
            sanitize(options.input, options.output, paths)
        else:
            print(json.dumps(analyze(options.input, paths), indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError, struct.error) as error:
        print(f"PAK trace: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

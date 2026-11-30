#!/usr/bin/env python3
"""Install or restore the matched DLL pair in a dedicated Proton test copy."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import tempfile

NAMES = ("d3d12.dll", "d3d12core.dll")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pair(directory):
    paths = [directory / name for name in NAMES]
    if not all(path.is_file() and not path.is_symlink() for path in paths):
        raise SystemExit(f"Expected a regular DLL pair in {directory}")
    return paths


def replace_pair(source, target):
    with tempfile.TemporaryDirectory(dir=target) as path:
        staging = Path(path)
        for dll in pair(source):
            shutil.copy2(dll, staging / dll.name)
        for name in NAMES:
            os.replace(staging / name, target / name)


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("action", choices=("install", "rollback"))
parser.add_argument("dll_directory", type=Path, help="DLL directory inside a separate Proton copy")
args = parser.parse_args()
target = args.dll_directory.resolve(strict=True)
backup = target / ".olr-original-dlls"
bundle = Path(__file__).resolve().parent
source = bundle / "experimental"
hashes = dict(line.strip().split(maxsplit=1)[::-1] for line in (bundle / "SHA256SUMS").read_text().splitlines())
if args.action == "install":
    if (target == bundle or target.is_relative_to(bundle) or backup.exists() or backup.is_symlink()):
        raise SystemExit("Use a separate Proton copy with no existing OLR backup")
    for dll in pair(source):
        if digest(dll) != hashes.get(f"experimental/{dll.name}"):
            raise SystemExit(f"Unexpected SHA-256 for {dll.name}")
    originals = pair(target)
    with tempfile.TemporaryDirectory(dir=target) as path:
        saved = Path(path) / "original"
        saved.mkdir()
        for dll in originals:
            shutil.copy2(dll, saved / dll.name)
        saved.rename(backup)
    try:
        replace_pair(source, target)
    except BaseException:
        replace_pair(backup, target)
        shutil.rmtree(backup)
        raise
else:
    if backup.is_symlink():
        raise SystemExit("Invalid rollback directory")
    for dll, saved in zip(pair(target), pair(backup), strict=True):
        if digest(dll) not in (digest(saved), hashes.get(f"experimental/{dll.name}")):
            raise SystemExit(f"Refusing to overwrite a changed {dll.name}")
    replace_pair(backup, target)
    shutil.rmtree(backup)
print(f"{args.action}: {target}")

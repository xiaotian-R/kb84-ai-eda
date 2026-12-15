"""Check the five KB84 v1.0.0 downloads against this checkout. Python 3.10+, offline."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import unicodedata
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "releases" / "v1.0.0"
ARCHIVES = {
    "KB84-EDA-v1.0.0.zip": ("hardware", "docs/KB84-v1.5.pdf", "docs/native-check.json", "verification"),
    "KB84-firmware-RevC.zip": ("firmware",),
    "KB84-manufacturing-v1.5.zip": ("manufacturing", "verification"),
    "KB84-reproduce-v1.0.0.zip": ("reproduce",),
    "KB84-explorer-v1.0.0.zip": ("explorer",),
}
LICENSES = ("LICENSE.md", "licenses/CC-BY-4.0.txt", "licenses/CERN-OHL-P-2.0.txt", "licenses/MIT.txt")
IGNORE = {".qa", "build", "__pycache__", ".git"}
BLOCK = 1024 * 1024


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha256(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(BLOCK), b""):
            result.update(block)
    return result.hexdigest()


def checksums():
    lines = (RELEASE / "SHA256SUMS.txt").read_text(encoding="utf-8-sig").splitlines()
    entries = {}
    for number, line in enumerate(lines, start=1):
        match = re.fullmatch(r"([a-fA-F0-9]{64})[ \t]+\*?([A-Za-z0-9_.-]+)", line)
        require(match, f"Malformed SHA256SUMS.txt line {number}")
        digest, filename = match.groups()
        require(filename in ARCHIVES and filename not in entries, f"Unexpected checksum entry: {filename}")
        entries[filename] = digest.lower()
    require(entries.keys() == ARCHIVES.keys(), "SHA256SUMS.txt must cover exactly the five downloads")
    downloads = {p.name for p in RELEASE.iterdir() if p.suffix.lower() == ".zip"}
    require(downloads == ARCHIVES.keys(), f"Download set differs: {sorted(downloads ^ ARCHIVES.keys())}")
    return entries


def files_for(roots):
    pending = [ROOT / name for name in (*roots, "LICENSE.md", "licenses")]
    files = {}
    while pending:
        path = pending.pop()
        require(not path.is_symlink() and path.resolve().is_relative_to(ROOT), f"Unsafe source: {path}")
        if path.is_dir():
            pending.extend(child for child in path.iterdir() if child.name not in IGNORE)
        else:
            require(path.is_file(), f"Missing regular source file: {path}")
            files[path.relative_to(ROOT).as_posix()] = path
    for name in LICENSES:
        require(name in files and files[name].stat().st_size > 0, f"Missing license: {name}")
    for name in roots:
        require(any(item == name or item.startswith(name + "/") for item in files), f"Empty source: {name}")
    return files


def safe_member(info, seen):
    # Work with the original ZIP name before zipfile truncates NUL or converts separators.
    original = info.orig_filename
    name = original.removesuffix("/")
    parts = name.split("/")
    require(original == info.filename and not re.search(r'[\x00-\x1f\\:*?"<>|]', original)
            and all(p and not p.endswith((" ", ".")) and p.casefold() not in IGNORE
                    and not re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?", p)
                    for p in parts), f"Unsafe ZIP path: {original!r}")
    key = unicodedata.normalize("NFC", name).casefold()
    require(key not in seen, f"Duplicate ZIP path: {name}")
    seen.add(key)
    kind = stat.S_IFMT(info.external_attr >> 16)
    require(kind in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG)
            and not info.flag_bits & 1, f"Special or encrypted member: {name}")
    return name


def check_archive(path, digest, roots):
    require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(ROOT),
            f"Invalid archive: {path.name}")
    require(sha256(path) == digest, f"SHA-256 mismatch: {path.name}")
    expected = files_for(roots)
    directories = {parent.as_posix() for file in expected for parent in Path(file).parents}
    seen = set()
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            name = safe_member(info, seen)
            if info.is_dir():
                require(name in directories and info.file_size == 0, f"Unexpected directory: {name}")
                continue
            require(name in expected, f"{path.name}: unexpected file {name}")
            source = expected.pop(name)
            # The live guide evolves. Pin the archived copy to the original v1.0.0 tag.
            if path.name == "KB84-reproduce-v1.0.0.zip" and name == "reproduce/README.md":
                require(info.file_size == 10428 and hashlib.sha256(archive.read(info)).hexdigest()
                        == "0e058d8972e8d4f64f3e15dbb2bdb05a7dad44eb3b3e6beb760e81ddcc0ef7a6",
                        "The archived reproduction guide differs from v1.0.0")
                continue
            require(info.file_size == source.stat().st_size, f"{path.name}: size mismatch for {name}")
            # Check bytes and CRC without ever extracting a download onto the filesystem.
            with source.open("rb") as local, archive.open(info) as member:
                while True:
                    data = local.read(BLOCK)
                    require(member.read(BLOCK) == data, f"{path.name}: contents differ for {name}")
                    if not data:
                        break
    require(not expected, f"{path.name}: missing {sorted(expected)[:5]}")
    print(f"PASS  {path.name}  SHA-256, paths, licenses and exact contents", flush=True)


def native_record():
    record = json.loads((ROOT / "docs/native-check.json").read_text(encoding="utf-8-sig"))
    expected = {
        "edaVersion": "4.1.128",
        "pages": ["P01_USB_INTERFACE", "P02_POWER", "P03_MCU", "P04_KEY_MATRIX",
                  "P05_RGB_CONTROL", "P06_RGB_A", "P07_RGB_B"],
        "copperLayers": 4, "schDrc": 0, "pcbDrc": 0, "ratlines": 0, "pcbBoolean": True,
        "electrical": {"components": 393, "nets": 222, "numberedPins": 1054,
                       "unconnectedNumberedPins": 13},
    }
    for key, value in expected.items():
        require(json.dumps(record.get(key), sort_keys=True) == json.dumps(value, sort_keys=True),
                f"Unexpected docs/native-check.json field: {key}")
    print("PASS  archived EDA 4.1.128 record, 7 sheets, 4 layers, no DRC findings or ratlines", flush=True)


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    native_record()
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONOPTIMIZE", None)
    for args in (
        ("reproduce/tools/check_inputs.py", "--released", "hardware/N32H473_KB84_PCB_V1_5"),
        ("firmware/check.py",),
        ("explorer/build.py", "--check"),
    ):
        print("Checking", *args, flush=True)
        subprocess.run([sys.executable, "-X", "utf8", "-B", *args], cwd=ROOT, env=env, check=True)
    hashes = checksums()
    for filename, roots in ARCHIVES.items():
        check_archive(RELEASE / filename, hashes[filename], roots)
    print("PASS  5/5 downloads verified, including the original v1.0.0 reproduction guide.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError, zipfile.BadZipFile,
            RuntimeError, EOFError, AttributeError) as error:
        raise SystemExit(f"FAIL  {error}") from None


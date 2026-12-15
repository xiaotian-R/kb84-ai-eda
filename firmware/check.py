"""Offline checks only. Never enumerates USB hardware, connects a probe or writes Flash."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
LOGS = ROOT / "kb84/verification"


def need(ok, reason):
    if not ok:
        sys.exit(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def manifest():
    files = set()
    for line in (ROOT / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        sha, filename = line.split("  ", 1)
        path = (ROOT / filename).resolve()
        need(path.is_relative_to(ROOT) and path.is_file(), f"Missing or invalid file: {filename}")
        need(filename not in files and digest(path.read_bytes()) == sha, f"Check failed: {filename}")
        files.add(filename)
    need({"build.py", "kb84/main.c", "prebuilt/KB84_flash.bin", "check.py"} <= files, "Invalid manifest")
    print(f"PASS: {len(files)} packaged files verified.", flush=True)


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def records():
    binary = (ROOT / "prebuilt/KB84_flash.bin").read_bytes()
    record = json.loads((LOGS / "program_revC.json").read_text(encoding="utf-8"))
    need(len(binary) == record["bytes"] == 8080 and digest(binary) == record["sha256"]
         and record["swd_readback_verified"] and int(record["address"], 16) == 0x08000000
         and digest(binary.ljust(8192, b"\xff")) == record["page0_sha256"]
         and record["adjacent_and_config_pages_before"] == record["adjacent_and_config_pages_after"],
         "Firmware does not match the recorded hardware run")
    keys = {k["switch_ref"]: k for k in rows(ROOT / "board/84键_坐标矩阵灯链.csv")}
    report = rows(LOGS / "KB84_按键测试_20261214161932.csv")
    expected = {f"SW{i}" for i in range(1,85)}
    need(len(report) == 84 and {row["物理位号"] for row in report} == expected == set(keys),
         "Unexpected or duplicate positions in the physical test log")
    cycles = 0
    for row in report:
        ref = row["物理位号"]
        key = keys[ref]
        count = int(row["完整按放次数"])
        need(row["当前结果"] == "通过" and count > 0, f"Incomplete press/release at {ref}")
        for source, column in [("行网络","row_net"), ("列网络","col_net"), ("二极管","diode_ref"), ("灯珠","led_ref")]:
            need(row[source] == key[column], f"{ref} differs from design: {column}")
        cycles += count
    print(f"PASS: RevC BIN and recorded SWD page verified. Archived test: 84/84 keys, {cycles} cycles.", flush=True)


def run(*args):
    print(">", *args, flush=True)
    env = os.environ.copy()
    env.pop("PYTHONOPTIMIZE", None)
    subprocess.run(args, check=True, cwd=ROOT, env=env)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="Rebuild, compare to RevC and run native and GUI tests")
    options = parser.parse_args()
    manifest()
    records()
    run(sys.executable, "-B", "kb84/tests/layout.py", "--check")
    run(sys.executable, "-B", "kb84/tests/probe_test.py")
    if options.all:
        for name in ("node", "clang", "wasm-ld", "arm-none-eabi-gcc", "arm-none-eabi-objcopy", "arm-none-eabi-size"):
            need(shutil.which(name), f"{name} not found in PATH. See README.md.")
        run(sys.executable, "-B", "build.py", "--verify")
        for test in ("keys_test.py", "usb_test.py"):
            run(sys.executable, "-B", "kb84/tests/" + test)
        for test in ("test.mjs", "tester.test.mjs"):
            run("node", "kb84/gui/" + test)
    print("PASS: offline checks complete. No hardware accessed.")

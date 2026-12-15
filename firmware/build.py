"""Build KB84 on a host with Python 3.10+ and Arm GNU Toolchain in PATH."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
KB = ROOT / 'kb84'
SOURCES = "main.c clock.c usb.c keys.c scan.c config.c store.c lights.c".split()
FLAGS = ("-mcpu=cortex-m4 -mthumb -Os -std=gnu11 -g -ffreestanding -fno-builtin "
         "-nostdlib -Wall -Wextra -Werror").split()


def run(tool, *args):
    exe = "arm-none-eabi-" + tool
    if not shutil.which(exe):
        sys.exit(f"Missing {exe}. Add Arm GNU Toolchain to PATH.")
    subprocess.run([exe, *args], cwd=KB, check=True)


def build():
    (KB / "build").mkdir(exist_ok=True)
    run("gcc", "--version")
    for name, base in [("ram", "0x20000000"), ("flash", "0x08000000")]:
        out = f"build/KB84_{name}"
        run("gcc", *FLAGS, f"-Wl,--defsym=IMAGE_BASE={base}", f"-Wl,-Map={out}.map",
            "-T", "kb.ld", *SOURCES, "-lgcc", "-o", out + ".elf")
        run("objcopy", "-O", "binary", out + ".elf", out + ".bin")
        if name == "flash":
            run("objcopy", "-O", "ihex", out + ".elf", out + ".hex")
        run("size", out + ".elf")
    data = (KB / "build/KB84_flash.bin").read_bytes()
    print("Flash:", len(data), "bytes, SHA256", hashlib.sha256(data).hexdigest())
    if len(data) > 8192 or len(data) % 8:
        print("WARNING: This image is outside the single-page limits of kb84/probe.py.")


def compare():
    reference = (ROOT / "prebuilt/KB84_flash.bin").read_bytes()
    if hashlib.sha256(reference).hexdigest() != "0aa471047550e15664393ecfd2db80d879eb38784388101ee16740c97983bbb3":
        sys.exit("Release BIN does not match RevC.")
    with tempfile.TemporaryDirectory(prefix="kb84-image-") as td:
        temp = Path(td) / "out.bin"
        for folder in (ROOT / "prebuilt", KB / "build"):
            for ext in ("bin", "elf", "hex"):
                source = folder / ("KB84_flash." + ext)
                if ext != "bin":
                    fmt = ["-I", "ihex"] if ext == "hex" else []
                    run("objcopy", *fmt, "-O", "binary", source, temp)
                if (source if ext == "bin" else temp).read_bytes() != reference:
                    sys.exit(f"Image differs: {source.relative_to(ROOT)}. Check source and compiler version.")
    print("PASS: rebuilt and prebuilt BIN, ELF and HEX payloads all match RevC.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Also compare all Flash payloads to RevC")
    options = parser.parse_args()
    build()
    if options.verify:
        compare()

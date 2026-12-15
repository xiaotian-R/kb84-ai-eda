"""Build or verify the independent KB84 design kit. No EDA client or network required."""
import argparse
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "reproduce"
OUTPUT = ROOT / "releases" / "KB84-from-scratch.zip"
TOOLS = "03_工具与接口"
# Deliberately enumerate the kit. Never collect a user's work/ or reference board.
FILES = (
    "README.md",
    "01_需求与设计规范/产品需求.md",
    "01_需求与设计规范/原理图与PCB设计规范.md",
    "02_实现步骤/实现步骤.md",
    *(f"{TOOLS}/{name}" for name in (
        "README.md", "LICENSE.txt", "eda.py", "project.js", "parts.js", "read_pins.js",
        "stock.py", "库存核对.md", "compare_nets.py", "网表核对.md",
        "check_project.py", "audit.js", "工程检查.md",
        "export_board.py", "export.js", "制造导出.md",
    )),
)


def contents():
    files = {}
    for name in FILES:
        path = SOURCE / name
        if path.resolve() != path.absolute() or not path.is_file():
            raise ValueError(f"Missing or linked source: {name}")
        files[name] = path.read_bytes()
        text = files[name].decode("utf-8-sig")
        if not text.strip():
            raise ValueError(f"Empty source: {name}")
        if name.endswith(".py"):
            compile(text, name, "exec")
        if name.endswith(".md"):
            for link in re.findall(r'\]\(([^)]+)\)', text):
                if link.startswith(("https://", "#")):
                    continue
                target = (path.parent / link.split("#")[0]).resolve().relative_to(SOURCE).as_posix()
                if target not in FILES:
                    raise ValueError(f"Link outside kit: {name} -> {link}")
    return files


def smoke(folder):
    tools = folder / TOOLS

    def run(script, *args, status=0):
        result = subprocess.run([sys.executable, "-X", "utf8", "-B", str(tools / script), *args],
                                cwd=folder, capture_output=True, timeout=30)
        if result.returncode != status:
            raise ValueError((result.stdout + result.stderr).decode("utf8", "replace"))
    for path in sorted(tools.glob("*.py")):
        run(path.name, "--help")
    run("stock.py", "--self-test")
    a, b = folder / "a.csv", folder / "b.csv"
    original = "ref,pin,net\nA,1,T\nB,2,T\nB,3,NC\n"
    a.write_text(original, encoding="utf8")
    b.write_text(original.replace(",T", ",auto"), encoding="utf8")
    run("compare_nets.py", a, b)
    for mutation in (original.replace("T", "other", 1), original.replace("NC", "T")):
        b.write_text(mutation, encoding="utf8")
        run("compare_nets.py", a, b, status=1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify without changing the ZIP")
    args = parser.parse_args()
    files = contents()
    if not args.check:
        with zipfile.ZipFile(OUTPUT, "w") as archive:
            for name, data in files.items():
                info = zipfile.ZipInfo(name)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, data)
    with zipfile.ZipFile(OUTPUT) as archive:
        if archive.namelist() != list(files) or archive.comment:
            raise SystemExit("Unexpected contents in design kit")
        for info in archive.infolist():
            expected = files[info.filename]
            if (info.comment or info.extra or info.file_size != len(expected)
                    or archive.read(info) != expected):
                raise SystemExit("Kit differs from source: " + info.filename)
        with tempfile.TemporaryDirectory(prefix="KB84 kit ") as tmp:
            archive.extractall(tmp)
            smoke(Path(tmp).resolve())
    print(f"PASS  Independent design kit: {len(files)} files, exact contents, links and offline tests.")


if __name__ == "__main__":
    main()

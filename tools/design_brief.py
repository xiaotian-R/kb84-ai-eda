"""Build or check the two-file brief for a new Codex session (standard library only)."""
import argparse
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "reproduce"
OUTPUT = ROOT / "releases" / "KB84-from-scratch.zip"


def contents():
    guide = (SOURCE / "README.md").read_text(encoding="utf-8")
    if guide.count("~~~text\n") != 1:
        raise ValueError("Expected a single task message in reproduce/README.md")
    prompt, end, _ = guide.split("~~~text\n")[1].partition("\n~~~")
    if not end or "产品需求.md" not in prompt:
        raise ValueError("Missing or incomplete task message")
    # Explicit list only. Never include a work directory, a project or reference data.
    return {"产品需求.md": (SOURCE / "产品需求.md").read_bytes(),
            "首条任务消息.txt": (prompt.strip() + "\n").encode("utf-8")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify without writing")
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
            raise SystemExit("Unexpected contents in design brief")
        for info in archive.infolist():
            expected = files[info.filename]
            if (info.comment or info.extra or info.file_size != len(expected)
                    or archive.read(info) != expected):
                raise SystemExit("Design brief differs from its source")
    print("PASS  Independent brief contains only the requirements and the initial prompt.")


if __name__ == "__main__":
    main()

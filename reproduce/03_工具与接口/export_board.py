"""Export manufacturing files from a verified check_project.py audit directory."""
import argparse
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

from check_project import Client, documents, fingerprint, pins, require, save, snapshot


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def reviewed(audit):
    report = read(audit / "report.json")
    checks = ("inputUnchanged", "copyUnchangedDuringCheck", "schDrcPassed", "pcbDrcPassed", "netlistsMatch")
    require(report["status"] == "PASS" and all(report[k] is True for k in checks)
            and report["schDrc"] == report["pcbDrc"] == report["ratlines"] == 0,
            "A passing audit is required")
    source = audit / "project-copy"
    require(not source.is_symlink() and source.resolve().parent == audit
            and fingerprint(source) == report.get("copySha256"), "Missing or changed audited project")
    refs = pins(read(audit / "pcb.json"))
    require(len(refs) == report["pcbComponents"] and refs == pins(read(audit / "schematic.json")),
            "Audit netlists disagree")
    return report, source, refs


def native(client, entry, dest):
    opts = dict(documents(entry), out=dest.as_posix())
    js = Path(__file__).with_name("export.js").read_text(encoding="utf-8-sig")
    script = dest.parent / "run.js"
    script.write_text("const options = " + json.dumps(opts) + ";\n" + js, encoding="utf-8")
    with client.session(entry) as sid:
        result = client.call("invoke", "--session", sid, "--ext-uuid", "eda",
                             "--timeout", "300000", "--code-file", str(script))
    sizes = json.loads(result) if isinstance(result, str) else result
    for name in ("Gerber.zip", "BOM.csv", "CPL.csv"):
        require((dest / name).stat().st_size == sizes[name] > 0, "Incomplete export " + name)


def table(path):
    with path.open(encoding="utf-16", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t", strict=True))


def validate(dest, layers, refs):
    with ZipFile(dest / "Gerber.zip") as z:
        require(z.testzip() is None, "Gerber ZIP CRC failure")
        files = {Path(p.filename).suffix.upper() for p in z.infolist() if p.file_size}
        needed = {".GTL", ".GBL", ".GKO", ".DRL"} | {f".G{i}" for i in range(1, layers - 1)}
        require(needed <= files, f"Missing CAM layers {sorted(needed - files)}")
    bom = []
    for row in table(dest / "BOM.csv"):
        parts = [s.strip() for s in row["Designator"].split(",")]
        require(len(parts) == int(row["Quantity"]), "BOM quantity mismatch")
        bom.extend(parts)
    cpl = [row["Designator"].strip() for row in table(dest / "CPL.csv")]
    for name, items in (("BOM", bom), ("CPL", cpl)):
        require(items and len(items) == len(set(items)) and set(items) <= refs.keys(),
                f"Missing, duplicate or unknown {name} designators")
    return {"bomParts": len(bom), "cplParts": len(cpl),
            "outsideBom": sorted(refs.keys() - set(bom)), "outsideCpl": sorted(refs.keys() - set(cpl))}


def archive(folder, target):
    expected = snapshot(folder)
    with ZipFile(target, "x", compression=ZIP_DEFLATED) as z:
        for name in sorted(expected):
            z.write(folder / name, name.as_posix())
    with ZipFile(target) as z:
        require(len(z.namelist()) == len(expected) and all(
            sha256(z.read(name.as_posix())).digest() == digest for name, digest in expected.items()
        ), "Project ZIP content mismatch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True, help="Completed audit directory")
    parser.add_argument("--out", type=Path, required=True, help="New directory outside the audit")
    parser.add_argument("--exe", type=Path, help="Installed desktop CLI executable")
    args = parser.parse_args()
    audit, out = args.audit.resolve(), args.out.resolve()
    require(not out.exists() and not out.is_relative_to(audit), "Choose a new directory outside the audit")
    report, source, refs = reviewed(audit)
    exe = args.exe or Path(os.environ.get("LOCALAPPDATA", ".")) / "Programs/lceda-pro/lceda-pro.exe"
    if not args.exe and not exe.is_file():
        exe = Path(shutil.which("lceda-pro") or shutil.which("easyeda-pro") or ".")
    require(exe.is_file(), "Set --exe to the installed EDA executable")

    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        copy = Path(tmp) / "project"
        dest = Path(tmp) / "exports"
        dest.mkdir()
        shutil.copytree(source, copy)
        digest = report["copySha256"]
        require(fingerprint(copy) == digest, "Project copy mismatch")
        entry, = copy.glob("*.eprj3")
        native(Client(str(exe.resolve())), entry, dest)
        counts = validate(dest, report["copperLayers"], refs)
        archive(copy, dest / "project.zip")
        require(fingerprint(copy) == fingerprint(source) == digest, "Project changed during export")
        hashes = {name.as_posix(): value.hex() for name, value in snapshot(dest).items()}
        save(dest / "build.json", dict(copySha256=digest, sha256=hashes, **counts))
        out.mkdir()
        for name in (*hashes, "build.json"):
            (dest / name).rename(out / name)
    print("PASS", out, json.dumps(counts, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit("FAIL: " + str(error))

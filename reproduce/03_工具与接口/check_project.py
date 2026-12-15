"""Audit a single-board folder project in a fresh, headless EasyEDA session."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def require(test, reason):
    if not test:
        raise ValueError(reason)


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def snapshot(folder):
    result = {}
    for path in folder.rglob("*"):
        require(not path.is_symlink() and path.resolve().is_relative_to(folder),
                f"Linked project member: {path.name}")
        if path.is_file():
            result[path.relative_to(folder)] = hashlib.sha256(path.read_bytes()).digest()
    return result


def fingerprint(folder):
    """Digest of all relative UTF-8 file names and content hashes in a project folder."""
    items = snapshot(Path(folder).resolve())
    digest = hashlib.sha256()
    for name, sha in sorted((path.as_posix(), value) for path, value in items.items()):
        digest.update(name.encode("utf-8") + b"\0" + sha)
    return digest.hexdigest()


def documents(entry):
    profile = json.loads(entry.read_text(encoding="utf-8-sig"))["profile"]
    board, = profile["boards"].values()
    schematic, = profile["schematics"].values()
    pcb, = profile["pcbs"].values()
    pages = list(profile["sheets"].values())
    require(board["uuid"] == pcb["board"] == schematic["board"] and pages and
            all(s["schematic_uuid"] == schematic["uuid"] for s in pages),
            "Expected one board, one PCB and one schematic with at least one sheet")
    sheets = [s["uuid"] for s in pages]
    require(len(set(sheets)) == len(sheets) and all(sheets) and pcb["uuid"], "Invalid document IDs")
    return {"sheets": sheets, "pcb": pcb["uuid"]}


class Client:
    def __init__(self, exe):
        self.exe = exe

    def call(self, *args):
        # Avoid piping background process handles into the caller. Do not save session lists.
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            process = subprocess.run([self.exe, *args], stdin=subprocess.DEVNULL, stdout=out,
                                     stderr=err, timeout=330 if args[0] == "invoke" else 90,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            out.seek(0)
            try:
                response = json.load(out)
            except ValueError as exc:
                err.seek(0)
                raise RuntimeError(f"{args[0]}: invalid CLI response, " +
                                   err.read(500).decode("utf-8", errors="replace")) from exc
        require(process.returncode == 0 and response.get("ok") is True,
                f"{args[0]}: {response.get('error')}")
        return response["value"]

    @contextmanager
    def session(self, project):
        prior = self.call("session", "list")
        require(isinstance(prior, list), "No session inventory")
        live = [s for s in prior if s.get("status") == "alive"]
        require(not any(Path(s["path"]).resolve() == project for s in live if s.get("path")),
                "The temporary project is already open")
        opened = self.call("open", "--headless", "--path", str(project))
        sid = opened["sessionId"]
        require(isinstance(sid, str) and sid and sid not in {s.get("sessionId") for s in live}
                and opened.get("headless") is True and Path(opened["path"]).resolve() == project,
                "Could not confirm ownership of a new, headless session")
        try:
            yield sid
        finally:
            closed = self.call("session", "close", "--session", sid, "--destroy")
            require(closed.get("status") == "closed" and closed.get("sessionId") == sid,
                    "Closing the dedicated session was not confirmed")

    def run(self, project, repour):
        options = dict(documents(project), repour=repour)
        js = Path(__file__).with_name("audit.js").read_text(encoding="utf-8-sig")
        script = project.parent.parent / ("repour.js" if repour else "cold.js")
        script.write_text("const options = " + json.dumps(options) + ";\n" + js, encoding="utf-8")
        with self.session(project) as sid:
            result = self.call("invoke", "--session", sid, "--ext-uuid", "eda",
                               "--timeout", "300000", "--code-file", str(script))
            return json.loads(result) if isinstance(result, str) else result


def pins(netlist):
    result = {}
    for item in netlist["components"].values():
        name = item["props"]["Designator"]
        require(isinstance(name, str) and name and name not in result,
                f"Missing or repeated designator: {name}")
        result[name] = {number: pin["net"] for number, pin in item["pinInfoMap"].items() if number}
        require(all(isinstance(net, str) for net in result[name].values()), f"Unknown net on {name}")
    require(any(result.values()), "No numbered component pins in netlist")
    return result


def audit(client, entry, out, repour, report):
    original = snapshot(entry.parent)
    try:
        copy = out / "project-copy"
        shutil.copytree(entry.parent, copy)
        require(original == snapshot(copy), "Copy verification failed")
        project = copy / entry.name
        if repour:
            print("Rebuilding copper and saving the working copy...", flush=True)
            result = client.run(project, True)
            report["repour"] = result
            require(result["saved"] is True and result["requested"] == result["rebuilt"] > 0,
                    "Unconfirmed save or unexpected number of rebuilt pours")
        cold = fingerprint(copy)
        report["copySha256"] = cold
        print("Opening a fresh session for native checks...", flush=True)
        data = client.run(project, False)
        report["copyUnchangedDuringCheck"] = cold == fingerprint(copy)
        for field in ("schematic", "pcb", "schDrc", "pcbDrc", "ratlines"):
            save(out / (field + ".json"), data[field])
        report.update(sheets=data["sheets"], copperLayers=data["copperLayers"],
                      ratlines=len(data["ratlines"]))
        for field in ("schDrc", "pcbDrc"):
            report[field] = len(data[field]["issues"])
            report[field + "Passed"] = data[field]["passed"]
        sch, pcb = pins(data["schematic"]), pins(data["pcb"])
        changed = sorted(ref for ref in sch.keys() | pcb.keys() if sch.get(ref) != pcb.get(ref))
        report.update(netlistsMatch=not changed, differingDesignators=changed,
                      schematicComponents=len(sch), pcbComponents=len(pcb))
        require(report["copyUnchangedDuringCheck"] and not changed and not report["ratlines"]
                and all(report[k + "Passed"] is True and report[k] == 0 for k in ("schDrc", "pcbDrc")),
                "Audit findings or unexpected copy changes. Inspect the report and detail files.")
    finally:
        report["inputUnchanged"] = original == snapshot(entry.parent)
    require(report["inputUnchanged"], "Input changed during verification")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--project", type=Path, required=True, help="Folder-format .eprj3 file")
    cli.add_argument("--out", type=Path, required=True, help="New directory outside the project")
    cli.add_argument("--repour", action="store_true", help="Rebuild and save the copy before checking")
    cli.add_argument("--exe", type=Path, help="Installed desktop CLI executable")
    args = cli.parse_args()
    exe = args.exe or Path(os.environ.get("LOCALAPPDATA", ".")) / "Programs/lceda-pro/lceda-pro.exe"
    if not args.exe and not exe.is_file():
        exe = Path(shutil.which("lceda-pro") or shutil.which("easyeda-pro") or ".")
    entry, out = args.project.resolve(), args.out.resolve()
    require(exe.is_file(), "Set --exe to the installed EDA executable")
    require(entry.is_file() and entry.suffix.lower() == ".eprj3", "Expected a folder-format .eprj3 file")
    require(not out.is_relative_to(entry.parent), "Output must be outside the source folder")
    out.mkdir(parents=True, exist_ok=False)
    report = {"status": "INCOMPLETE", "repourRequested": args.repour, "inputUnchanged": None}
    save(out / "report.json", report)
    try:
        audit(Client(str(exe.resolve())), entry, out, args.repour, report)
        report["status"] = "PASS"
    except Exception as error:
        report.update(status="FAIL", error=str(error))
        raise
    finally:
        save(out / "report.json", report)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit("FAIL: " + str(error))

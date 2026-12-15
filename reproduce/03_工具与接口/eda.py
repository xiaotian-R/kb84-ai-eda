"""Local headless CLI for a fresh project, device checks and user-authored JS."""
import argparse
import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

from check_project import Client, documents, require, save


def executable(override):
    path = override or Path(os.environ.get("LOCALAPPDATA", ".")) / "Programs/lceda-pro/lceda-pro.exe"
    if not override and not path.is_file():
        path = Path(shutil.which("lceda-pro") or ".")
    require(path.is_file(), "Install the desktop client or specify --exe")
    return str(path.resolve())


def create_index(folder):
    # Empty local folder index. The editor creates and saves the electrical documents.
    folder.mkdir(parents=True, exist_ok=False)
    for name in ("sch", "pcb"):
        (folder / name).mkdir()
    owner = uuid.uuid4().hex
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    profile = {k: {} for k in ("boards", "schematics", "sheets", "pcbs", "panels",
                                "simSchematics", "simulations", "blockSymbols")}
    profile["owner"] = {"uuid": owner}
    entry = folder / (folder.name + ".eprj3")
    save(entry, dict(format="folder", name=folder.name, owner_uuid=owner, creator_uuid=owner,
                     modifier_uuid=owner, created_at=now, updated_at=now, archive=False,
                     content="", thumb="", cbb_project=0, ticket=1, g_ticket=1, boards=[],
                     block_symbol_attrs_groups={}, default_sheet="", branch_uuid="", pcb_count=0,
                     profile=profile, config={"defaultSheet": "", "settings": {}}))
    return entry


def invoke(client, entry, script, params):
    with client.session(entry) as sid:
        return client.call("invoke", "--session", sid, "--code-file", str(script.resolve()),
                           "--args", json.dumps(params, ensure_ascii=True), "--timeout", "240000")


def input_project(path):
    entry = path.resolve(strict=True)
    require(entry.is_file() and entry.suffix.lower() == ".eprj3", "Expected a local .eprj3 file")
    return entry


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--exe", type=Path, help="Path to lceda-pro.exe")
    subs = cli.add_subparsers(dest="cmd", required=True)
    subs.add_parser("info", help="Read CLI version and mode")
    subs.add_parser("init", help="Create and reopen an empty project").add_argument("folder", type=Path)
    for name in ("parts", "run", "pins"):
        sub = subs.add_parser(name)
        sub.add_argument("project", type=Path)
        if name == "run":
            sub.add_argument("script", type=Path, help="Trusted JS to execute in this project")
        if name == "parts":
            sub.add_argument("items", nargs="*", help="Cnumber=MPN (defaults to the required parts)")
        if name == "pins":
            sub.add_argument("side", choices=["sch", "pcb"])
            sub.add_argument("output", type=Path)
    args = cli.parse_args()
    app = executable(args.exe)
    client = Client(app)
    here = Path(__file__).resolve().parent
    project_js = here / "project.js"
    if args.cmd == "info":
        help_text = subprocess.run([app, "--help"], capture_output=True, timeout=40, check=True,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.decode("utf8")
        require(all(k in help_text for k in ["open", "headless", "invoke"]), "Unsupported desktop CLI")
        print(app, help_text.strip().splitlines()[0], client.call("mode", "query"), sep="\n")
        return
    if args.cmd == "init":
        entry = create_index(args.folder.resolve())
        created = invoke(client, entry, project_js, {"create": True})
        ids = documents(entry)
        require(created == ids, "Saved project does not match the newly created documents")
        result = invoke(client, entry, project_js, {"create": False, "expected": ids})
        require(result == ids and documents(entry) == ids, "Reopen check failed")
        print("PASS  Created, saved and reopened", entry)
        return
    entry = input_project(args.project)
    ids = documents(entry)
    if args.cmd == "parts":
        from stock import DEFAULT
        items = args.items or [r[0] + "=" + r[1] for r in DEFAULT]
        parsed = []
        for item in items:
            code, _, model = item.partition("=")
            require(re.fullmatch(r"C[0-9]+", code) and model.strip(), "Expected Cnumber=MPN")
            parsed.append(dict(code=code, model=model))
        require(len({p["code"] for p in parsed}) == len(parsed), "Duplicate part number")
        result = invoke(client, entry, here / "parts.js", {"items": parsed})
        require(isinstance(result, list) and len(result) == len(parsed), "Incomplete library data")
    elif args.cmd == "run":
        script = args.script.resolve(strict=True)
        require(script.is_file() and script.suffix == ".js", "Expected a trusted .js file")
        with client.session(entry) as sid:
            opened = client.call("invoke", "--session", sid, "--code-file", str(project_js),
                                 "--args", json.dumps({"create": False, "expected": ids}), "--timeout", "240000")
            require(opened == ids, "Wrong project or sheet inventory")
            result = client.call("invoke", "--session", sid, "--code-file", str(script),
                                 "--args", json.dumps(ids), "--timeout", "240000")
    else:
        import csv
        target = args.output.resolve()
        require(not target.is_relative_to(entry.parent) and not target.exists(),
                "Specify a new CSV outside the project")
        rows = invoke(client, entry, here / "read_pins.js", dict(ids, layout=args.side == "pcb"))
        require(isinstance(rows, list) and rows and len({(r, n) for r, n, _ in rows}) == len(rows),
                "Expected unique physical pins")
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["位号", "物理脚号", "网络"])
            writer.writerows(sorted(rows))
        print(f"PASS  {len(rows)} pins from {args.side} -> {target}")
        return
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.exit("FAIL: " + str(exc))

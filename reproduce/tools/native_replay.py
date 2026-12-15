"""Replay the KB84 V1.5 native EDA checks in a disposable copy. Windows, Python 3.9+."""
import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path


HERE = Path(__file__).resolve().parent
BOM = "KB84_V1_5_BOM.csv"
CPL = "KB84_V1_5_CPL.csv"
GERBER = "KB84_PCB_V1_5_Gerber.zip"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load(path):
    return json.loads(path.read_text("utf-8-sig"))


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(directory):
    return {f.relative_to(directory).as_posix(): sha(f) for f in sorted(directory.rglob("*")) if f.is_file()}


class Client:
    def __init__(self, exe, logs, opts):
        self.exe, self.logs, self.opts = exe, logs, opts

    def call(self, name, args, timeout=90):
        print(name, flush=True)
        out = self.logs/(name+".json")
        err = self.logs/(name+".stderr.txt")
        with out.open("wb") as stdout, err.open("wb") as stderr:
            proc = subprocess.run([str(self.exe), *args], stdin=subprocess.DEVNULL, stdout=stdout,
                                  stderr=stderr, timeout=timeout, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        try:
            response = load(out)
        except (UnicodeError, ValueError) as exc:
            raise RuntimeError("CLI returned invalid JSON; inspect " + str(out)) from exc
        require(proc.returncode == 0 and response.get("ok") is True, f"{name}: {response.get('error')}")
        return response["value"]

    @contextmanager
    def owned_session(self, project, stage):
        prior = self.call(stage+"-sessions", ["session","list"])
        require(isinstance(prior,list), "Invalid session enumeration")
        live = [s for s in prior if s.get("status")=="alive"]
        require(not any(Path(s["path"]).resolve()==project for s in live if s.get("path")), "Copy is already open")
        opened = self.call(stage+"-open", ["open","--path",str(project),"--headless"])
        sid = opened.get("sessionId")
        require(isinstance(sid,str) and sid and sid not in {s.get("sessionId") for s in live}
                and opened.get("headless") is True and Path(opened["path"]).resolve()==project,
                "CLI did not create an independent headless session for the requested copy")
        try:
            yield sid
        finally:
            closed = self.call(stage+"-close", ["session","close","--session",sid,"--destroy"])
            require(closed.get("status")=="closed" and closed.get("sessionId")==sid, "Could not close owned session")

    def invoke(self, mode, sid):
        opts = dict(self.opts, mode=mode)
        script = self.logs/(mode+".js")
        script.write_text("const opts="+json.dumps(opts)+";\n"+(HERE/"native.js").read_text("utf8"),encoding="utf8")
        value = self.call(mode, ["invoke","--session",sid,"--ext-uuid","eda","--code-file",str(script),
                                 "--timeout","300000"], timeout=330)
        return json.loads(value) if isinstance(value,str) else value


def netlist_parts(netlist):
    parts = {}
    for comp in netlist["components"].values():
        props = comp["props"]
        ref = props["Designator"]
        require(ref and ref not in parts, f"Invalid or repeated reference {ref}")
        parts[ref] = {"mpn":props["Manufacturer Part"], "sku":props["Supplier Part"],
                      "pins":{pin:record["net"] for pin,record in comp["pinInfoMap"].items() if pin}}
    return parts


def partition(parts):
    groups = defaultdict(list)
    nc = []
    for ref, component in parts.items():
        for pin, net in component["pins"].items():
            if net:
                groups[net].append((ref,pin))
            else:
                nc.append((ref,pin))
    normalized = sorted(("" if re.fullmatch(r"\$\d+N\d+",net) else net, sorted(pads))
                        for net,pads in groups.items())
    return normalized, sorted(nc)


def verify_electrical(schematic, pcb, golden):
    opts = netlist_parts(schematic)
    board = netlist_parts(pcb)
    require(opts==board, "Native schematic and native PCB differ in component identity or pin netlist")
    expected = golden["components"]
    require(board.keys()==expected.keys(), "Wrong designators for the KB84 V1.5 baseline")
    for ref,part in board.items():
        require((part["mpn"],part["sku"]) == (expected[ref]["mpn"],expected[ref]["sku"]), "Part mismatch: "+ref)
    groups, nc = partition(board)
    require((groups,nc)==partition(expected), "Topology, a named net, or NC pins differ from V1.5")
    return {"components":len(board),"nets":len(groups),"numberedPins":sum(len(v["pins"]) for v in board.values()),
            "unconnectedNumberedPins":len(nc)}


def table(path):
    with path.open(encoding="utf16", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def check_exports(target, native, parts):
    expected_names = {BOM,CPL,GERBER}
    require(isinstance(native,list) and len(native)==3 and {r["name"] for r in native}==expected_names,
            "Unexpected native export list")
    for record in native:
        path=target/record["name"]
        require(path.is_file() and path.stat().st_size==record["bytes"] and record["bytes"]>0,"Bad export "+path.name)
    seen = set()
    for row in table(target/BOM):
        refs = [r.strip() for r in row["Designator"].split(",")]
        require(len(refs)==int(row["Quantity"]),"BOM quantity mismatch")
        for ref in refs:
            require(ref not in seen and ref in parts,"BOM reference duplicated or unknown "+ref)
            require(row["Supplier Part"]==parts[ref]["sku"] and row["Manufacturer Part"]==parts[ref]["mpn"],
                    "BOM part mismatch "+ref)
            seen.add(ref)
    coords=table(target/CPL)
    require(seen==parts.keys() and len(coords)==len(parts) and {r["Designator"] for r in coords}==seen,
            "Native BOM/CPL reference coverage differs")
    with zipfile.ZipFile(target/GERBER) as z:
        require(z.testzip() is None, "Gerber ZIP failed CRC")
        files = {Path(s.filename).name for s in z.infolist() if s.file_size}
        for name in ("Gerber_TopLayer.GTL","Gerber_BottomLayer.GBL","Gerber_InnerLayer1.G1","Gerber_InnerLayer2.G2",
                     "Gerber_BoardOutlineLayer.GKO","Drill_PTH_Through.DRL","Drill_NPTH_Through.DRL"):
            require(name in files,"Missing CAM layer "+name)
    return {n:sha(target/n) for n in sorted(expected_names)}


def run(source, output, exe, repour):
    before = snapshot(source.parent)
    report={"status":"RUNNING","inputManifest":source.name,"inputFiles":before,"repourRequested":repour}
    write(output/"run.json",report)
    try:
        clone=output/"project-copy"
        shutil.copytree(source.parent,clone)
        require(snapshot(clone)==before, "Copy differs from input")
        project=clone/source.name
        profile=load(project)["profile"]
        pcbs=profile["pcbs"]
        sheets=profile["sheets"]
        require(len(pcbs)==1 and len(profile["schematics"])==1 and len(sheets)==7,
                "Expected V1.5 structure: one PCB, one schematic, seven sheets")
        logs=output/"native-log"
        logs.mkdir()
        files=output/"native-export"
        files.mkdir()
        client=Client(exe,logs,{"sheet":next(iter(sheets.values()))["uuid"],
                                "pcb":next(iter(pcbs.values()))["uuid"],"out":files.as_posix()})
        if repour:
            with client.owned_session(project,"pour") as sid:
                report["repour"] = client.invoke("repour",sid)
        cold_input=snapshot(clone)
        report["coldInputFiles"]=cold_input
        with client.owned_session(project,"cold") as sid:
            capture=client.invoke("capture",sid)
            for key in ("schematic","pcb","schDrc","pcbDrc","ratlines"):
                write(output/(key+".json"),capture[key])
            report["eda"]={"pages":capture["pages"],"copperLayers":capture["layers"],"schDrc":len(capture["schDrc"]),
                           "pcbDrc":len(capture["pcbDrc"]),"ratlines":len(capture["ratlines"]),"pcbBoolean":capture["pcbDrcPassed"]}
            write(output/"run.json",report)
            require({p["uuid"] for p in capture["pages"]} == {p["uuid"] for p in sheets.values()} and capture["layers"]==4,
                    "Native page inventory or layer count differs")
            require(not capture["schDrc"] and not capture["pcbDrc"] and capture["pcbDrcPassed"] is True
                    and not capture["ratlines"], "DRC findings or ratlines; see output JSON")
            golden=load(HERE/"v15-electrical.json")
            report["electrical"]=verify_electrical(capture["schematic"],capture["pcb"],golden)
            report["exports"]=check_exports(files, client.invoke("export",sid),golden["components"])
        require(snapshot(clone)==cold_input, "Cold verification or export changed the disposable copy")
        require(snapshot(source.parent)==before, "Input folder changed during replay")
        report["inputUnchanged"]=True
        report["status"]="PASS"
    except Exception as exc:
        report["inputUnchanged"]=snapshot(source.parent)==before
        report["status"]="FAIL"
        report["error"]=str(exc)
        raise
    finally:
        write(output/"run.json",report)
    print(json.dumps({k:report[k] for k in ("status","electrical","inputUnchanged")}), flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project",type=Path,required=True,help="Input folder-format .eprj3 file")
    parser.add_argument("--out",type=Path,required=True,help="New output directory outside input project")
    parser.add_argument("--exe",type=Path,default=Path(os.environ.get("LOCALAPPDATA","."))/"Programs/lceda-pro/lceda-pro.exe")
    parser.add_argument("--repour",action="store_true",help="Repour/save the disposable copy before a fresh cold-open")
    args=parser.parse_args()
    source,output,exe=(p.resolve() for p in (args.project,args.out,args.exe))
    require(source.is_file() and source.suffix.lower()==".eprj3","Choose an extracted .eprj3 file")
    require(exe.is_file(),"EDA executable missing; set --exe")
    require(not output.is_relative_to(source.parent),"Output must be outside the source project")
    output.mkdir(parents=True,exist_ok=False)
    run(source,output,exe,args.repour)


if __name__=="__main__":
    try:
        main()
    except Exception as problem:
        print("FAIL:",problem,file=sys.stderr)
        sys.exit(1)

"""Offline checks for the KB84 V1.5 design inputs. Python 3.10+, standard library."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
INPUT = HERE.parent / "inputs"
LOGS = HERE.parent / "evidence"


def need(ok, message):
    if not ok:
        raise ValueError(message)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def rows(filename):
    with (INPUT / filename).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def near(a, b):
    return abs(float(a) - b) < 0.0001  # mm


def catalog(parts):
    bom = rows("商城选型基线.csv")
    need(len(bom) == len({r["C编号"] for r in bom}) == 28, "expected 28 distinct SKUs")
    placement = rows("393件_摆位约束.csv")
    by_ref = {r["位号"]: r for r in placement}
    need(len(placement) == len(parts) == 393 and by_ref.keys() == parts.keys(),
         "placement reference list")
    assigned = set()
    through, supplied = set(), set()
    for row in bom:
        sku = row["C编号"]
        refs = [s.strip() for s in row["位号"].split(",")]
        need(len(refs) == int(row["单板数量"]), f"{sku}: quantity")
        for ref in refs:
            need(ref not in assigned and ref in parts, f"{ref}: duplicate or unexpected part")
            assigned.add(ref)
            need(parts[ref]["sku"] == by_ref[ref]["C编号"] == sku, f"{ref}: SKU")
            need(parts[ref]["mpn"] == row["制造商型号"], f"{ref}: MPN")
            need(by_ref[ref]["官方封装名"] == row["官方库封装名称"], f"{ref}: footprint name")
            if row["装配方式"] != "SMT":
                through.add(ref)
            if row["采购方式"] != "立创商城":
                supplied.add(ref)
    need(assigned == parts.keys() and through == {"J2", "J3"} and supplied == {"U1"},
         "BOM coverage, headers or customer-supplied components")
    return by_ref


def electrical(parts, matrix):
    pins = rows("全板逐脚连接.csv")
    need([r for r in pins if r["位号"] == "U1"] == rows("U1引脚分配.csv"), "U1 pin table")
    expected = {(ref, pin): net for ref, part in parts.items() for pin, net in part["pins"].items()}
    need(len(pins) == len(expected) == 1054, "pin count")
    need(sum(not net for net in expected.values()) == 13, "NC count")
    pages = matrix["pages"]
    page_of = {ref: p["name"] for p in pages for ref in p["components"]}
    need(len(pages) == 7 and len(set(page_of.values())) == 7 and
         sum(len(p["components"]) for p in pages) == 393 and page_of.keys() == parts.keys(),
         "sheet membership")
    seen = set()
    names = defaultdict(set)
    sheets = defaultdict(set)
    for p in pins:
        ref = p["位号"]
        k = (ref, p["脚号"])
        need(k in expected and k not in seen, f"{k}: missing or repeated pin")
        seen.add(k)
        net = p["V1.5原生网络"]
        need(expected[k] == net and p["C编号"] == parts[ref]["sku"], f"{k}: pin or SKU")
        need(p["原理图页"] == page_of[ref], f"{k}: sheet")
        need(p["连接状态"] == ("connected" if net else "NC") and
             bool(net) == bool(p["设计功能网络"]), f"{k}: NC status")
        if net:
            names[net].add(p["设计功能网络"])
            sheets[net].add(p["原理图页"])
    need(len(names) == 222 and all(len(v) == 1 for v in names.values()) and
         len(set.union(*names.values())) == 222, "native-to-logical net map")
    for page in pages:
        cross = {n for n, s in sheets.items() if len(s) > 1 and page["name"] in s}
        need(cross == set(page["crossPageNets"]), page["name"] + ": cross-page nets")
    return expected


def switches(pins, matrix, placed):
    layout = rows("84键_坐标矩阵灯链.csv")
    need(len(layout) == 84, "key count")
    holes = defaultdict(list)
    for hole in rows("轴位孔系.csv"):
        holes[hole["轴座位号"]].append((hole["孔类型"], float(hole["中心X_mm"]),
                                      float(hole["中心Y向下_mm"]), float(hole["直径mm"])))
    need(len(holes) == 84, "switch hole groups")
    enabled, pixels, grid = set(), set(), set()
    for i, k in enumerate(layout, 1):
        sw, d = f"SW{i}", f"D{i}"
        need((k["switch_ref"], k["diode_ref"]) == (sw, d), f"{sw}: switch and diode")
        row, col = int(k["matrix_row"]), int(k["matrix_col"])
        enabled.add((row, col))
        grid.add((int(k["physical_row"]), int(k["physical_col"])))
        need(pins[sw, "1"] == k["col_net"] == f"COL{col}" and
             pins[d, "1"] == k["row_net"] == f"ROW{row}" and
             pins[sw, "2"] == pins[d, "2"] != "", f"{sw}: matrix path")
        x, y = float(k["key_x_mm"]), float(k["key_y_down_mm"])
        socket = placed[sw]
        need(socket["器件安装面"] == "底面" and near(socket["原点X_mm"], x-.635) and
             near(socket["原点Y向下_mm"], y-3.81) and float(socket["EDA原生角度_deg"]) == 180,
             f"{sw}: bottom socket")
        reference = [("轴心", 0, 0, 3.9878), ("MX辅助定位", 5.08, 0, 1.7018),
                     ("MX辅助定位", -5.08, 0, 1.7018), ("轴座自带孔", 2.54, -5.08, 3),
                     ("轴座自带孔", -3.81, -2.54, 3)]
        need(len(holes[sw]) == 5 and all(
            any(kind == typ and near(px, x+dx) and near(py, y+dy) and near(dia, diam)
                for typ, px, py, dia in holes[sw]) for kind, dx, dy, diam in reference),
             f"{sw}: mechanical holes")
        g = int(k["rgb_global_index"])
        chain, offset = divmod(g, 42)
        pixels.add(g)
        led, cap = f"LED{g+1}", f"C{g+301}"
        need((led, cap) == (k["led_ref"], k["led_cap_ref"]) and
             (k["rgb_chain"], int(k["rgb_chain_index"])) == ("AB"[chain], offset)
             and k["chain_last"] == str(offset == 41), f"{sw}: light order")
        source = f"RGB_{k['rgb_chain']}_DIN" if offset == 0 else pins[f"LED{g}", "1"]
        need(pins[led, "3"] == source != "" and bool(pins[led, "1"]) == (offset != 41) and
             pins[led, "2"] == pins[cap, "2"] == "GND" and
             pins[led, "4"] == pins[cap, "1"] == "5V_LED", f"{led}: light path or bypass")
        lamp = placed[led]
        need(lamp["器件安装面"] == "顶面" and near(k["led_x_mm"], x) and
             near(k["led_y_down_mm"], y+5.08) and near(lamp["原点X_mm"], x) and
             near(lamp["原点Y向下_mm"], y+5.08) and
             float(lamp["EDA原生角度_deg"]) == float(k["led_angle_native_deg"]), f"{led}: position")
    need(pixels == set(range(84)), "duplicate LEDs")
    expected = {(r,c) for r in range(6) for c in range(16)}
    unused = {(p["row"],p["col"]) for p in matrix["matrixUnused"]}
    need((matrix["matrixRows"], matrix["matrixCols"]) == (6,16) and
         len(unused) == 12 and enabled == expected - unused, "6 x 16 switch matrix")
    need(Counter(r for r,c in enabled) == dict(enumerate(matrix["electricalRowCounts"])),
         "electrical row counts")
    need(grid == {(r,c) for r,n in enumerate(matrix["physicalRowCounts"]) for c in range(n)}
         and len(grid) == 84, "physical rows or columns")


def verify_files(directory, hashes):
    for file, digest in hashes.items():
        path = (directory / file).resolve()
        need(path.is_relative_to(directory.resolve()) and path.is_file(), f"missing {file}")
        need(hashlib.sha256(path.read_bytes()).hexdigest() == digest, f"SHA256 mismatch: {file}")


def verify_project(directory, original):
    # Keep a portable fingerprint of the anonymized export for the standalone archive.
    # Select one whole manifest rather than accepting a mix of public and private files.
    changes = {
        "matrix_layout.json": "7a1c4931e5d70032e80a114a434e0f2b3543237c294f92181d16257382f82265",
        "N32H473_KB84_PCB_V1_5.eprj3": "7ec541f7169e8933a92d863030456e2297209f0f2899e25d5632ad8a141fd6b0"
    }
    public = {**original, **changes}
    need(len(public) == len(original) == 14, "unexpected reference file list")
    index = HERE.parents[1] / "verification" / "public-project.json"
    if index.is_file():
        need(read_json(index)["projectFiles"] == public, "unexpected public project manifest")
    file = directory / "matrix_layout.json"
    need(file.is_file(), "missing matrix_layout.json")
    is_public = hashlib.sha256(file.read_bytes()).hexdigest() == public[file.name]
    verify_files(directory, public if is_public else original)
    status = "anonymized public" if is_public else "archived original"
    print(f"PASS  14 {status} V1.5 files verified by SHA-256")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--released", type=Path, metavar="DIRECTORY",
                        help="also verify 14 public or 14 original V1.5 project files")
    args = parser.parse_args()
    history = read_json(LOGS / "native-replay.json")
    # This is an evidence cross-check. It never opens an EDA client or contacts the network.
    verify_files(HERE, history["toolFilesSha256"])
    parts = read_json(HERE / "v15-electrical.json")["components"]
    matrix = read_json(INPUT / "矩阵与页面.json")
    pcb = read_json(INPUT / "板框与机械约束.json")
    need(pcb["outlineMm"] == dict(width=316,height=140,cornerRadius=3) and
         pcb["keyPitchMm"] == 19.05 and len(pcb["mountingHoles"]) == 8 and
         len(pcb["stabilizerHoles"]) == 16 and len(pcb["u1EPviaPatternMm"]) == 9,
         "board dimensions, pitch, bores or via pattern")
    placed = catalog(parts)
    pins = electrical(parts, matrix)
    switches(pins, matrix, placed)
    print("PASS  7 pages, 393 components, 28 SKUs, 1054 numbered pins, 222 nets, 13 NC")
    print("PASS  84 switch paths, 12 unused positions, 420 switch holes, 2 x 42 LEDs")
    if args.released:
        verify_project(args.released, history["inputFiles"])
    print("Offline only. No new DRC, stock lookup or hardware test.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise SystemExit(f"FAIL  {exc}") from None

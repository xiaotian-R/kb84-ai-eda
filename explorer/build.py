"""Rebuild the standalone KB84 explorer from V1.5 board data and the RevC sample report."""
import argparse
import csv
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
SOURCES = {
    "layout": "board/84键_坐标矩阵灯链.csv",
    "nets": "board/全板逐脚连接.csv",
    "pins": "board/U1引脚分配.csv",
    "report": "kb84/verification/KB84_按键测试_20261214161932.csv",
    "firmware": "kb84/layout.h",
}


def expect(condition, message):
    if not condition:
        raise ValueError(message)


def load(root):
    raw = {k: (root / name).read_bytes() for k, name in SOURCES.items()}

    def table(name):
        return list(csv.DictReader(io.StringIO(raw[name].decode("utf-8-sig"))))

    def array(name, size):
        src = raw["firmware"].decode("utf-8")
        match = re.search(rf"\b{name}\[{size}\]\s*=\s*\{{([^}}]+)\}}", src)
        expect(match, f"Missing {name} in layout.h")
        values = list(map(int, re.findall(r"\d+", match[1])))
        expect(len(values) == size, f"{name} length")
        return values

    matrix = array("matrix_pos", 84)
    lights = array("led_index", 84)
    columns = array("column_pin", 16)
    actions = array("key_default", 84)
    rows = table("layout")
    pins = table("pins")
    nets = table("nets")
    report = table("report")
    by_ref = {r["物理位号"]: r for r in report}
    by_pin = {(r["位号"], r["脚号"]): r for r in nets}
    expect(len(nets) == len(by_pin) == 1054, "Physical pin count")
    expect(len(rows) == len(report) == len(by_ref) == 84, "Expected 84 unique switches")
    expect(len(pins) == 49 and all(p == by_pin["U1", p["脚号"]] for p in pins), "U1 pin file mismatch")
    expect(len(set(p["脚号"] for p in pins)) == len(pins), "Duplicate U1 pin")
    expect(len(set(matrix)) == 84 and sorted(lights) == list(range(84)), "Duplicate matrix or LED index")
    expect(len(set(r["导出时间"] for r in report)) == 1, "Mixed report timestamps")

    def pin(ref, n):
        return by_pin[ref, str(n)]

    def net(name, *terminals):
        group = [pin(ref, n) for ref, n in terminals]
        expect(all(p["设计功能网络"] == name and p["连接状态"] == "connected" for p in group),
               f"{name}: design net mismatch")
        native = {p["V1.5原生网络"] for p in group}
        expect(len(native) == 1 and "" not in native, f"{name}: native net mismatch")
        return native.pop()

    gpio = {}
    for p in pins:
        name = p["设计功能网络"]
        if re.fullmatch(r"(?:COL|ROW)\d+|RGB_DATA[12]", name):
            expect(name not in gpio, f"Duplicate {name}")
            gpio[name] = [p["原生符号脚名"], int(p["脚号"])]
    expect(len(gpio) == 24, "Expected 6 rows, 16 columns and two RGB signals")
    for j, mapping in enumerate(columns):
        bank, n = divmod(mapping, 16)
        expect(gpio[f"COL{j}"][0] == f"P{'ABC'[bank]}{n}", f"COL{j} GPIO mismatch")
    for j in range(6):
        expect(gpio[f"ROW{j}"][0] == f"PA{j}", f"ROW{j} GPIO mismatch")
    for name, signal, input_n, output_n, resistor, led in (
        ("A", "RGB_DATA1", 2, 3, "R213", "LED1"),
        ("B", "RGB_DATA2", 5, 6, "R214", "LED43"),
    ):
        net(signal, ("U1", gpio[signal][1]), ("U6", input_n))
        net(f"RGB_{name}_DATA_BUF", ("U6", output_n), (resistor, 1))
        net(f"RGB_{name}_DIN", (resistor, 2), (led, 3))

    result = []
    widths = Counter()
    pairing = set()
    for index, row in enumerate(rows):
        i = index + 1
        sw, diode = f"SW{i}", f"D{i}"
        expect(row["switch_ref"] == sw and row["diode_ref"] == diode, f"{sw} order")
        measurement = by_ref[sw]
        r, c = int(row["matrix_row"]), int(row["matrix_col"])
        rowname, colname = f"ROW{r}", f"COL{c}"
        expect(rowname == row["row_net"] and colname == row["col_net"] and matrix[index] == 16*r+c, sw)
        net(colname, ("U1", gpio[colname][1]), (sw, 1))
        net(rowname, ("U1", gpio[rowname][1]), (diode, 1))
        internal = net(f"KEY_{i:03d}", (sw, 2), (diode, 2))
        expect((pin(diode, 1)["原生符号脚名"], pin(diode, 2)["原生符号脚名"]) == ("K", "A"), f"{diode} polarity")
        expect(internal not in pairing, f"Duplicate native net {internal}")
        pairing.add(internal)
        led = lights[index] + 1
        chain, ordinal = ("A" if led <= 42 else "B"), (led - 1) % 42 + 1
        lamp = f"LED{led}"
        expect(lamp == row["led_ref"] and row["rgb_chain"] == chain and
               int(row["rgb_chain_index"]) + 1 == ordinal and int(row["rgb_global_index"]) + 1 == led, f"{lamp} order")
        if ordinal > 1:
            net(f"RGB_{chain}_{ordinal-1:02d}_DO", (f"LED{led-1}", 1), (lamp, 3))
        if ordinal == 42:
            expect(pin(lamp, 1)["连接状态"] == "NC", f"{lamp} chain end")
        cap = row["led_cap_ref"]
        net("5V_LED", (lamp, 4), (cap, 1))
        net("GND", (lamp, 2), (cap, 2))
        expect([measurement[k] for k in ("行网络", "列网络", "二极管", "灯珠")] ==
               [rowname, colname, diode, lamp], f"{sw} report mismatch")
        cycles = int(measurement["完整按放次数"])
        expect(measurement["当前结果"] == "通过" and cycles > 0, f"{sw} incomplete historical test")
        width, physical = float(row["width_u"]), int(row["physical_row"])
        x, y = float(row["key_x_mm"]), float(row["key_y_down_mm"])
        lx, ly = float(row["led_x_mm"]), float(row["led_y_down_mm"])
        expect(abs(x - (5.6 + (widths[physical] + width/2) * 19.05)) < .001 and
               abs(y - (29.525 + 19.05 * physical)) < .001, f"{sw} physical position")
        widths[physical] += width
        result.append(dict(i=i, key=row["legend"], code=row["default_keycode"], action=actions[index],
                           row=r, col=c, wire=internal, u=width, x=round(x, 5), y=round(y, 5), led=led,
                           lx=round(lx, 5), ly=round(ly, 5), cap=cap, chain=chain, ordinal=ordinal,
                           result=measurement["当前结果"], cycles=cycles))
    expect(widths == Counter({i: 16 for i in range(6)}), "Unexpected physical row widths")
    expect(sum(k["cycles"] for k in result) == 85, "Unexpected sample size")
    return dict(keys=result, gpio=gpio, date=report[0]["导出时间"],
                sources={n: hashlib.sha256(raw[k]).hexdigest() for k, n in SOURCES.items()})


def build(root):
    template = (HERE / "template.html").read_text(encoding="utf-8")
    expect(template.count("@@KB84@@") == 1, "Missing template slot")
    payload = json.dumps(load(root), ensure_ascii=False, separators=(",", ":"))
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return template.replace("@@KB84@@", payload).encode("utf-8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--firmware", type=Path, default=HERE.parent / "firmware")
    cli.add_argument("--check", action="store_true", help="Compare index.html to a clean rebuild")
    args = cli.parse_args()
    doc = build(args.firmware)
    output = HERE / "index.html"
    if args.check:
        expect(output.read_bytes() == doc, "Outdated explorer. Run build.py again.")
    else:
        output.write_bytes(doc)
    print("PASS: 84 switches, 49 MCU pins, 1054 physical pins, 2 x 42 LEDs, 85 cycles, RevC layout.")


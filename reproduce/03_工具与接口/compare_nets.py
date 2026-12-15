"""按物理脚集合核对两份或三份 UTF-8 CSV。详见同目录《网表核对.md》。"""

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path


def read_pins(path):
    pins = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.reader(f, strict=True)
        header = [s.strip().lower() for s in next(rows, [])]
        fields = []
        for aliases in (("位号", "ref", "refdes"), ("物理脚号", "脚号", "pin"), ("网络", "网络名", "net")):
            matches = [i for i, s in enumerate(header) if s in aliases]
            if len(matches) != 1:
                raise ValueError(f"表头须有且仅有一个 {aliases[0]} 列")
            fields.append(matches[0])
        for row in rows:
            if not row:
                continue
            if len(row) != len(header):
                raise ValueError(f"第 {rows.line_num} 行列数与表头不符")
            ref, pin, net = (row[i].strip() for i in fields)
            if not (ref and pin and net):
                raise ValueError(f"第 {rows.line_num} 行有空字段，未连接脚须明确写 NC")
            if (ref, pin) in pins:
                raise ValueError(f"第 {rows.line_num} 行重复物理脚 {ref}.{pin}")
            pins[ref, pin] = "NC" if net.upper() == "NC" else net
    if not pins:
        raise ValueError("没有物理脚数据")
    return pins


def format_pins(pins):
    return ", ".join(f"{ref}.{pin}" for ref, pin in sorted(pins))


def compare(base, other, keep):
    """比较共同的有网引脚在两个方向上的分组，单独报告缺脚、多脚及 NC 变化。"""
    for kind, pins in (("缺脚", base.keys() - other.keys()), ("多脚", other.keys() - base.keys())):
        if pins:
            yield f"{kind}  {format_pins(pins)}"

    groups = defaultdict(lambda: defaultdict(list))
    for pin in sorted(base.keys() & other.keys()):
        old, new = base[pin], other[pin]
        if "NC" in (old, new):
            if old != new:
                yield f"NC 异常  {format_pins([pin])}  {old!r} -> {new!r}"
            continue
        groups[old][new].append(pin)

    # 一个基准网对应多个目标网是分网，反向一对多是合网。
    reverse = defaultdict(dict)
    for old, destinations in groups.items():
        for new, pins in destinations.items():
            reverse[new][old] = pins
            if old != new and (old in keep or new in keep):
                yield f"网名变化  {old!r} -> {new!r}  {format_pins(pins)}"
    for kind, arrow, mapping in (("分网", "->", groups), ("合网", "<-", reverse)):
        for net, parts in mapping.items():
            if len(parts) > 1:
                detail = " | ".join(f"{name!r} [{format_pins(pins)}]" for name, pins in parts.items())
                yield f"{kind}  {net!r} {arrow} {detail}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path, help="基准 CSV")
    parser.add_argument("schematic", type=Path, help="待核对 CSV")
    parser.add_argument("pcb", nargs="?", type=Path, help="第二份待核对 CSV")
    parser.add_argument("--keep-name", action="append", default=[], metavar="NET",
                        help="同时要求指定网络保持原名，可重复指定")
    args = parser.parse_args()
    tables = {}
    for path in (args.base, args.schematic, args.pcb):
        if path is None:
            continue
        try:
            tables[path] = read_pins(path)
        except (OSError, ValueError, csv.Error) as error:
            parser.error(f"{path}  {error}")

    base = tables[args.base]
    keep = set(args.keep_name)
    unknown = keep - (set(base.values()) - {"NC"})
    if unknown:
        parser.error(f"基准中找不到指定有名网络 {sorted(unknown)}")

    failed = False
    for path in (args.schematic, args.pcb):
        if path is None:
            continue
        diff = list(compare(base, tables[path], keep))
        if diff:
            failed = True
            print(f"FAIL  {path}  与 {args.base} 存在差异")
            for line in diff:
                print("  " + line)
        else:
            print(f"PASS  {path}  与 {args.base} 的 {len(base)} 个物理脚连接一致")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())

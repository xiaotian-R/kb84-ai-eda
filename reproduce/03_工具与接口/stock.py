"""匿名核对国内立创商城零售与 SMT 库存。只读，结果写入标准输出。"""
import argparse
import csv
from datetime import datetime, timezone
from http.client import HTTPException
import json
import re
import sys
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

DEFAULT = [
    ("C55638834", "N32H473CEU7", 1, "客供", "https://item.szlcsc.com/59752528.html"),
    ("C41430893", "CPG151101S11-16", 84, "商城", "https://item.szlcsc.com/43288200.html"),
    ("C48586673", "XL-1515RGBC-2812B", 84, "商城", "https://item.szlcsc.com/50855283.html"),
]
REQUIRED = ("C编号", "型号", "单板用量", "商品页")
MAX_BYTES = 8 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def validate(rows):
    seen = set()
    for i, r in enumerate(rows, 2):
        if None in r or any(r.get(k) is None for k in REQUIRED):
            raise ValueError(f"第 {i} 行缺少必填列或列数不匹配")
        code, model, qty, url = (r[k] for k in REQUIRED)
        if not re.fullmatch(r"C[0-9]+", code) or code in seen:
            raise ValueError(f"第 {i} 行 C 编号格式错误或重复，请按料号汇总")
        seen.add(code)
        if not re.fullmatch(r"https://item\.szlcsc\.com/[0-9]+\.html", url):
            raise ValueError(f"第 {i} 行仅允许 https://item.szlcsc.com/数字.html")
        if not model.strip() or not re.fullmatch(r"[1-9][0-9]{0,11}", qty):
            raise ValueError(f"第 {i} 行需要准确型号和正整数单板用量")
        r.setdefault("供货", "商城")
        r.setdefault("装配", "通孔" if r.get("装配核对") == "通孔装配" else "SMT")
        if r["供货"] not in ("商城", "客供") or r["装配"] not in ("SMT", "通孔", "手焊"):
            raise ValueError(f"第 {i} 行供货或装配方式错误")
        if r["供货"] == "客供" and code != DEFAULT[0][0]:
            raise ValueError(f"第 {i} 行仅指定主控允许客供")
        if "预留量" in r and not re.fullmatch(r"[0-9]{1,12}", r["预留量"] or ""):
            raise ValueError(f"第 {i} 行预留量需为非负整数")
    if not seen:
        raise ValueError("空清单")


def load(path):
    if path:
        with open(path, encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, strict=True)
            keys = reader.fieldnames or []
            if not set(REQUIRED) <= set(keys) or len(keys) != len(set(keys)):
                raise ValueError("CSV 列名重复或缺少 " + "、".join(REQUIRED))
            rows = list(reader)
    else:
        rows = [dict(zip((*REQUIRED, "供货"), (c, m, str(n), u, s))) for c, m, n, s, u in DEFAULT]
    validate(rows)  # 全表通过校验之后才允许第一次访问
    return rows


def fetch(url):
    request = Request(url, headers={"Cache-Control": "no-cache"})
    with build_opener(NoRedirect()).open(request, timeout=15) as response:
        page = response.read(MAX_BYTES + 1)
    if len(page) > MAX_BYTES:
        raise ValueError("页面超出限制")
    script = re.search(rb'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    if not script:
        raise ValueError("页面缺少商品数据")
    return json.loads(script[1])["props"]["pageProps"]


def evaluate(row, boards, reserve, query=fetch):
    extra = int(row.get("预留量", reserve))
    need = int(row["单板用量"]) * boards + extra
    result = {k: row[k] for k in (*REQUIRED, "供货", "装配")}
    result.update(板数=boards, 预留量=extra, 需求量=need)
    shop = smt = label = generated = None
    status = "未知"
    note = ""
    try:
        props = query(row["商品页"])
        web = props["webData"]
        record = web["productRecord"]
        if (record["productCode"], record["productModel"]) != (row["C编号"], row["型号"]):
            raise ValueError("C 编号或型号不匹配")
        stamp = props.get("pageGeneratedAt")
        if isinstance(stamp, str) and re.fullmatch(r"[0-9T.Z:+-]{10,40}", stamp):
            generated = stamp
        smt_label = record.get("smtLabel")
        if smt_label in ("SMT基础库", "SMT扩展库"):
            label = smt_label
        shop = record.get("stockNumber")
        smt = web.get("smtStockNumber")
        flag = record.get("hasStockNow")
        if type(shop) is not int or shop < 0 or flag != ("yes" if shop else "no"):
            shop = None
        if type(smt) is not int or smt < 0:
            smt = None
        placed = row["装配"] == "SMT"
        if row["供货"] == "客供":
            status = "客供待确认"
        elif (shop is not None and shop < need) or (placed and smt is not None and smt < need):
            status = "不足"
        elif shop is not None and (not placed or (smt is not None and label)):
            status = "充足"
        else:
            note = "必需库存或 SMT 标识缺失、异常"
    except HTTPError as e:
        note = f"HTTP {e.code}"
    except (OSError, HTTPException, UnicodeError, json.JSONDecodeError) as e:
        note = type(e).__name__
    except (KeyError, TypeError, AttributeError, RecursionError):
        note = "商品数据结构异常"
    except ValueError as e:
        note = str(e)
    result.update(商城现货=shop if shop is not None else "未知", SMT库存=smt if smt is not None else "未知",
                  SMT标识=label or "未知", 商城缺口=max(0, need-shop) if shop is not None else "未知",
                  SMT缺口=("不适用" if row["装配"] != "SMT" else max(0, need-smt) if smt is not None else "未知"),
                  结论=status, 查询时间UTC=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  页面生成时间=generated or "未知", 备注=note)
    return result


def self_test():
    r = load(None)[1]
    info = dict(productCode=r["C编号"], productModel=r["型号"], stockNumber=170,
                hasStockNow="yes", smtLabel="SMT扩展库")
    web = dict(productRecord=info, smtStockNumber=170)
    sample = lambda row: evaluate(row, 2, 2, lambda _: {"webData": web})
    assert sample(r)["结论"] == "充足" and sample(r)["需求量"] == 170
    web["smtStockNumber"] = 169
    assert sample(r)["SMT缺口"] == 1 and sample(r)["结论"] == "不足"
    assert sample(dict(r, 装配="通孔"))["结论"] == "充足"
    del web["smtStockNumber"]
    assert sample(dict(r, SMT库存=200))["结论"] == "未知"
    info.update(stockNumber=0, hasStockNow="no")
    assert sample(dict(r, 预留量="3"))["商城缺口"] == 171
    assert sample(dict(r, 供货="客供"))["结论"] == "客供待确认"
    def offline(_):
        raise TimeoutError
    assert evaluate(r, 1, 0, offline)["商城现货"] == "未知"
    assert sample(dict(r, 型号=r["型号"].lower()))["商城现货"] == "未知"
    assert sample(dict(r, C编号="C1"))["结论"] == "未知"
    assert evaluate(r, 1, 0, lambda _: {})["结论"] == "未知"
    for bad in ([r, r], [dict(r, 商品页=r["商品页"] + "?x")], [dict(r, 单板用量="0")],
                [dict(r, 供货="客供")], [dict(r, 商品页="https://item.szlcsc.com.example/1.html")]):
        try:
            validate(bad)
        except ValueError:
            continue
        raise AssertionError("不应接受非法清单")
    print("离线自测通过")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--csv", help="UTF-8 物料表，默认查询产品需求指定的三款料号")
    p.add_argument("--boards", type=int, default=1, help="计划板数，默认 1")
    p.add_argument("--reserve", type=int, default=0, help="每种物料额外预留的件数，默认 0")
    p.add_argument("--self-test", action="store_true", help="离线自测")
    opts = p.parse_args()
    if opts.self_test:
        if not __debug__:
            p.error("离线自测请勿使用 -O")
        self_test()
        return 0
    if opts.boards < 1 or opts.reserve < 0:
        p.error("板数需为正整数，预留量需为非负整数")
    try:
        rows = load(opts.csv)
    except (OSError, ValueError, csv.Error) as e:
        p.error(str(e))
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8", newline="")
    writer = None
    failed = False
    for row in rows:
        data = evaluate(row, opts.boards, opts.reserve)
        if not writer:
            writer = csv.DictWriter(sys.stdout, fieldnames=list(data))
            writer.writeheader()
        writer.writerow(data)
        failed |= data["结论"] not in ("充足", "客供待确认")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())

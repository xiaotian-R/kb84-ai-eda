"""Compare the plotted copper, edge artwork and Excellon geometry of two KB84 exports."""
import argparse
from collections import Counter
from dataclasses import replace
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path, PurePosixPath
import re
import sys
import warnings
from zipfile import ZipFile


LAYERS = ('.GTL', '.G1', '.G2', '.GBL', '.GKO')
DRILLS = ('Drill_PTH_Through.DRL', 'Drill_NPTH_Through.DRL', 'Drill_PTH_Through_Via.DRL')


def digest(content):
    return sha256(content).hexdigest()


def checked_parse(parser, text, allowed_warning=None):
    with warnings.catch_warnings(record=True) as records:
        warnings.simplefilter('always')
        result = parser.from_string(text)
    messages = list(dict.fromkeys(str(w.message) for w in records))
    for message in messages:
        if allowed_warning is None or allowed_warning not in message:
            raise ValueError(f'Unreviewed parser warning: {message}')
    if not result.objects:
        raise ValueError('No drawing or drill objects found')
    return result, messages


def canonical_linear_region(primitive):
    """Drop a repeated consecutive point only when every edge in the polygon is straight."""
    if type(primitive).__name__ != 'ArcPoly' or any(c is not None for c in primitive.arc_centers):
        return primitive, 0
    pts = []
    for pt in primitive.outline:
        if not pts or pts[-1] != pt:
            pts.append(pt)
    dropped = len(primitive.outline) - len(pts)
    if not dropped:
        return primitive, 0
    remaining = max(0, len(primitive.arc_centers) - dropped)
    return replace(primitive, outline=pts, arc_centers=[None]*remaining), dropped


def compare_layer(payloads, parser, mm):
    objects = []
    for content in payloads:
        text = content.decode('utf-8-sig')
        if '%IPNEG*%' in text or 'M02*' not in text:
            raise ValueError('Expected positive native Gerber artwork with an end marker')
        doc, _ = checked_parse(parser, text)
        objects.append(doc.objects)
    left, right = objects
    mismatches = []
    normalized = []
    primitive_count = 0
    for i, (old, new) in enumerate(zip(left, right)):
        a = list(old.to_primitives(unit=mm))
        b = list(new.to_primitives(unit=mm))
        if not a or not b:
            raise ValueError(f'Cannot certify empty/unsupported drawable {i}')
        primitive_count += len(a)
        if old.polarity_dark != new.polarity_dark or len(a) != len(b):
            mismatches.append(i)
            continue
        if a == b:
            continue
        duplicates = [0, 0]
        for x,y in zip(a,b):
            x, nx = canonical_linear_region(x)
            y, ny = canonical_linear_region(y)
            duplicates[0] += nx
            duplicates[1] += ny
            if x != y:
                mismatches.append(i)
                break
        else:
            normalized.append({'绘图对象索引（从0起）': i, '原版、本次各自合并的相邻重复直线顶点数': duplicates})
    return {'一致':len(left)==len(right) and not mismatches,
            '原版绘图对象':len(left), '本次绘图对象':len(right),
            '共同索引范围中原版基本图元数':primitive_count,
            '经重复点归一化后相等的对象':normalized,
            '共同索引范围中不同的对象总数':len(mismatches),'首十个差异索引':mismatches[:10]}


def drill_features(payload, parser, mm):
    text = payload.decode('utf-8-sig')
    if not re.search(r'\bM30\b', text):
        raise ValueError('Missing Excellon end marker')
    doc, _ = checked_parse(parser, text, 'G90 header statement found after end of header')
    features = Counter()
    for o in doc.objects:
        prims = list(o.to_primitives(unit=mm))
        if len(prims) != 1:
            raise ValueError('Unsupported compound drill operation')
        p = prims[0]
        kind = type(p).__name__
        if kind == 'Circle':
            key = ('圆孔', 2*p.r, (p.x,p.y), (p.x,p.y))
        elif kind == 'Line':
            a,b = sorted(((p.x1,p.y1), (p.x2,p.y2)))
            key = ('槽孔', p.width, a,b)
        else:
            raise ValueError(f'Unsupported drill primitive {kind}')
        features[key] += 1
    return features


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('reference', type=Path)
    p.add_argument('export', type=Path)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--module-path', type=Path, help='Optional existing directory containing the installed Gerbonara package')
    a = p.parse_args()
    if a.out.resolve() in {a.reference.resolve(),a.export.resolve()}:
        p.error('Report cannot overwrite either input')
    if a.module_path:
        sys.path.insert(0, str(a.module_path.resolve()))
    try:
        from gerbonara.rs274x import GerberFile
        from gerbonara.excellon import ExcellonFile
        from gerbonara.utils import MM
    except ImportError as exc:
        p.error(f'{exc}. Install gerbonara==1.6.3 or pass --module-path.')
    if version('gerbonara') != '1.6.3':
        p.error('This check was validated with gerbonara==1.6.3')
    srcs = [a.reference, a.export]
    sacks = []
    for src in srcs:
        with ZipFile(src) as z:
            if z.testzip() is not None:
                raise ValueError('ZIP CRC failed')
            bag = {}
            for n in z.namelist():
                if n.endswith('/'):
                    continue
                key = PurePosixPath(n).name.upper()
                if key in bag:
                    raise ValueError(f'Duplicate export filename: {key}')
                bag[key] = z.read(n)
            sacks.append(bag)
    report = {'工具版本':'KB84-CAM-v1','解析器':'gerbonara '+version('gerbonara'),
              '文件次序':['2026-12-01 原始发布（第一个参数）','重导出（第二个参数）'],
              '原始ZIP_SHA256':digest(srcs[0].read_bytes()), '重导出ZIP_SHA256':digest(srcs[1].read_bytes()),
              '绘图检查':'按文件绘图顺序比较正负曝光与已展开光圈/线宽/圆弧的毫米基本图元。仅全直线区域可合并连续重复顶点，采用坐标精确相等。等价图形如果采取不同的绘图分解，本工具可能报差异。',
              '钻孔检查':'比较全部孔和直槽的几何多重集合，含重复次数、直径或槽宽及端点。PTH、NPTH 及过孔参考文件分别检查。',
              '范围之外':'丝印、阻焊、锡膏及文档层未做几何对比。此检查不验证原理图、网络拓扑、SMT 工艺或硬件实测。',
              '图层':{},'钻孔':{}}
    for ext in LAYERS:
        payloads=[]
        for bag in sacks:
            keys = [k for k in bag if k.endswith(ext)]
            if len(keys)!=1:
                raise ValueError(f'Expected one {ext} file, found {len(keys)}')
            payloads.append(bag[keys[0]])
        result=compare_layer(payloads,GerberFile,MM)
        result['成员文件字节一致']=payloads[0]==payloads[1]
        report['图层'][ext]=result
    collections = {}
    for name in DRILLS:
        contents = [bag[name.upper()] for bag in sacks]
        old,new = [drill_features(content,ExcellonFile,MM) for content in contents]
        removed=old-new; added=new-old
        report['钻孔'][name]={'一致':old==new,'原版、本次孔槽总数':[old.total(),new.total()],
                              '原版、本次直槽数':[sum(v for k,v in c.items() if k[0]=='槽孔') for c in (old,new)],
                              '原有多出的孔槽数':removed.total(),'本次多出的孔槽数':added.total(),
                              '成员文件字节一致':contents[0]==contents[1]}
        collections[name]=(old,new)
    subset = all(not(via-full) for via,full in zip(collections[DRILLS[2]],collections[DRILLS[0]]))
    report['两个版本的过孔参考文件均为主PTH的几何子集']=subset
    ok = subset and all(r['一致'] for group in ('图层','钻孔') for r in report[group].values())
    report['结论']='指定图层及钻孔几何一致' if ok else '存在差异，须审查具体图层或钻孔'
    a.out.parent.mkdir(parents=True,exist_ok=True)
    a.out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n','utf8')
    print(report['结论'])
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())

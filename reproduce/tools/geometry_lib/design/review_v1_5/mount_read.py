from collections import defaultdict
from shapely.geometry import LineString,Polygon
from shapely.strtree import STRtree
from pcb_records import compact,load,main_doc,body_records
from plan_top_slot_repairs import model
def crossings(source):
    ds=compact(load(source));board=main_doc(ds)
    wires=body_records(board,'LINE'); result=[]
    for lid in (1,2):
        _,features=model(ds,lid)
        sw=[r for r in wires if r['body']['layerId']==lid]
        curves=[LineString([(b['startX']*.0254,-b['startY']*.0254),(b['endX']*.0254,-b['endY']*.0254)]) for r in sw for b in [r['body']]]
        tree=STRtree(curves)
        refs=defaultdict(list)
        for f in features:
            ref=f['ref']
            if ref[:1] in 'RCD' and ref[1:].isdigit() and f['kind']=='copper':refs[ref].append(f)
        for ref,fs in refs.items():
            if len(fs)!=2:continue
            a,b=[f['geometry'] for f in fs]; gap=a.union(b).convex_hull.difference(a.union(b)).buffer(-.015)
            if gap.is_empty:continue
            nets={f['net'] for f in fs}
            for i in tree.query(gap):
                row=sw[i];p=row['body']
                if p['netName'] in nets:continue
                if curves[i].intersection(gap).length<.02:continue
                result.append(dict(ref=ref,net=p['netName'],layer=lid,id=row['head']['id'],insideMm=curves[i].intersection(gap).length,
                                   bodyBounds=[round(z,5) for z in a.union(b).bounds],corridor=gap.wkt))
    return result

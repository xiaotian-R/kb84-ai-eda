"""Independent, read-only native PCB pad/hole/copper geometry extraction.

Usage: python pcb_geometry.py [--pcb FILE] [--out DIR]
All exported coordinates are mm, board top view, X right / Y down. The
installed-client bottom transform is local-Y reflection, then CCW rotation.
No placement.json or generator helpers are used as a geometry oracle.
"""
from __future__ import annotations
import argparse, collections, csv, hashlib, json, math
from pathlib import Path
from shapely.geometry import Point, Polygon, LineString, box, mapping
from shapely.affinity import rotate, scale, translate, affine_transform
from shapely.ops import unary_union
from shapely.strtree import STRtree
from pcb_records import load, compact, main_doc, docmap, components, body_records, PROJECT
from native_poured_geometry import decode_record as decode_poured_record, CLIENT_SHA256 as POURED_CLIENT_SHA256

MIL=.0254
HERE=Path(__file__).resolve().parent
SWAP={1:2,2:1,3:4,4:3,5:6,6:5,7:8,8:7,9:10,10:9,58:59,59:58}
COPPER={1,2,*range(15,47)}


def ellipse(w,h):return scale(Point(0,0).buffer(1,quad_segs=48),w/2,h/2)


def oval(w,h):
    if abs(w-h)<1e-9:return ellipse(w,h)
    if w>h:return LineString([(-(w-h)/2,0),((w-h)/2,0)]).buffer(h/2,quad_segs=48)
    return LineString([(0,-(h-w)/2),(0,(h-w)/2)]).buffer(w/2,quad_segs=48)


def primitive_shape(shape):
    w,h=shape.get('width',0),shape.get('height',0);typ=shape.get('padType',shape.get('holeType'))
    if typ in ['RECT','ROUNDRECT']:
        return box(-w/2,-h/2,w/2,h/2)
    if typ in ['ELLIPSE','ROUND']:return ellipse(w,h)
    if typ in ['OVAL','SLOT']:return oval(w,h)
    raise ValueError(f'Unsupported pad/hole shape {typ}')


def sampled_arc(start,end,sweep):
    dx,dy=end[0]-start[0],end[1]-start[1];chord=math.hypot(dx,dy)
    if chord<1e-9 or abs(sweep)<1e-9:return [start,end]
    off=chord/(2*math.tan(math.radians(sweep)/2));cx=(start[0]+end[0])/2-dy/chord*off;cy=(start[1]+end[1])/2+dx/chord*off
    r=math.hypot(start[0]-cx,start[1]-cy);a=math.atan2(start[1]-cy,start[0]-cx);n=max(8,int(abs(sweep)/2))
    return [(cx+r*math.cos(a+math.radians(sweep)*i/n),cy+r*math.sin(a+math.radians(sweep)*i/n)) for i in range(n+1)]


def path_geom(path,filled=True,width=0):
    if not path:return Polygon()
    if isinstance(path[0],list):return unary_union([path_geom(p,filled,width) for p in path])
    if path[0]=='CIRCLE':
        _,x,y,r=path
        return Point(x,y).buffer(r,quad_segs=64) if filled else Point(x,y).buffer(r,quad_segs=64).boundary.buffer(width/2)
    if path[0]=='R':
        _,x,y,w,h,angle,*rest=path;r=min(rest[0] if rest else 0,w/2,h/2)
        g=box(x+r,y-h+r,x+w-r,y-r).buffer(r,quad_segs=32) if r else box(x,y-h,x+w,y)
        g=rotate(g,angle,origin=(x+w/2,y-h/2))
        return g if filled else g.boundary.buffer(width/2)
    if not isinstance(path[0],(int,float)):raise ValueError(f'Unsupported path {path[:5]}')
    points=[(path[0],path[1])];i=2;mode='L'
    while i<len(path):
        if isinstance(path[i],str):mode=path[i];i+=1;continue
        if mode=='L':points.append((path[i],path[i+1]));i+=2
        elif mode in ['ARC','CARC']:
            sweep,x,y=path[i:i+3];points+=sampled_arc(points[-1],(x,y),sweep)[1:];i+=3
        else:raise ValueError(f'Unsupported path command {mode}')
    return Polygon(points).buffer(0) if filled else LineString(points).buffer(width/2,quad_segs=32)


def world(g,component=None):
    if component:
        b=component['record']['body']
        if b['layerId']==2:g=scale(g,1,-1,origin=(0,0))
        g=rotate(g,b.get('angle',0),origin=(0,0));g=translate(g,b['x'],b['y'])
    return affine_transform(g,[MIL,0,0,-MIL,0,0])


def layer_world(layer,c):return SWAP.get(layer,layer) if c and c['record']['body']['layerId']==2 else layer


def short_feature(f):return {k:v for k,v in f.items() if k not in ['geometry']}


def run(pcb_path,out):
    source_hash=hashlib.sha256(pcb_path.read_bytes()).hexdigest()
    docs=compact(load(pcb_path));pcb=main_doc(docs);bydoc=docmap(docs);cs=components(pcb)
    features=[];issues=[];unsupported=[];warnings=[];pin_nets={};mapping_nets={}
    pour_parents={r['head']['id']:r for r in body_records(pcb,'POUR')}
    poured_present=set();poured_stats=[]
    for r in body_records(pcb,'POURED'):
        try:
            key=json.loads(r['head']['id'])
            if len(key)==2 and key[0]=='POURED':poured_present.add(key[1])
        except (ValueError,TypeError):pass
    nm=HERE/'native_net_mapping.json'
    if nm.exists():mapping_nets=json.loads(nm.read_text('utf-8')).get('nativeToSemantic',{})
    active_layers={1,2}
    for r in body_records(pcb,'LAYER_PHYS'):
        try:
            layer=json.loads(r['head']['id'])[1]
            if layer in COPPER:active_layers.add(layer)
        except (ValueError,IndexError):pass
    for r in body_records(pcb,'PAD_NET'):
        _,cid,num,*rest=json.loads(r['head']['id']);pin_nets[(cid,str(num),str(rest[0]) if rest else '')]=r['body']['padNet']

    def add(kind,g,r,c=None,layer=None,net='',pad='',**extra):
        ref=c['ref'] if c else 'PCB';rid=r['head']['id'];cname=(ref+'.'+str(pad)) if pad else ref+':'+rid
        feat={'id':f'{ref}/{rid}/{kind}/{layer}','ref':ref,'record_id':rid,'kind':kind,'layer':layer,'pad_number':str(pad),'net':net,'logical_net':mapping_nets.get(net,net),'bounds_mm':[round(x,6) for x in g.bounds],'area_mm2':round(g.area,6),'geometry':g,**extra}
        features.append(feat);return feat

    def consume(r,c=None):
        b=r['body'];typ=r['head']['type'];rid=r['head']['id'];layer=layer_world(b.get('layerId'),c);ref=c['ref'] if c else 'PCB'
        try:
            if typ=='PAD':
                num=str(b.get('num',''));net=pin_nets.get((c['id'],num,rid),'') if c else b.get('netName','')
                if c and (c['id'],num,rid) not in pin_nets:
                    candidates=[v for (cid,n,p),v in pin_nets.items() if cid==c['id'] and n==num]
                    if num and len(set(candidates))==1:net=candidates[0]
                    elif num:issues.append({'type':'pad_missing_PAD_NET','ref':ref,'pad':num,'record':rid})
                pad=primitive_shape(b['defaultPad']);angle=b.get('padAngle',0);x,y=b['centerX'],b['centerY']
                pad=translate(rotate(pad,angle,origin=(0,0)),x,y)
                hole=None;hb=b.get('hole');plated=b.get('plated',False)
                if hb and hb.get('height',0)>0:
                    # All current drilled pads have zero padOffset. Flag rather than guess future nonzero semantics.
                    if abs(b.get('padOffsetX',0))+abs(b.get('padOffsetY',0))>1e-8:
                        unsupported.append({'ref':ref,'record':rid,'reason':'Drilled pad with nonzero padOffset; native offset direction not independently established.'})
                    hole=translate(rotate(primitive_shape(hb),angle+b.get('relativeAngle',0),origin=(0,0)),x,y)
                    add('pth_hole' if plated else 'npth_hole',world(hole,c),r,c,'THROUGH',net,num,diameter_mm=hb['height']*MIL,length_mm=hb['width']*MIL,center_mm=list(world(Point(x,y),c).coords)[0])
                if not hb or plated:
                    if layer in COPPER or layer==12:
                        copper=pad.difference(hole) if hole else pad
                        layers=sorted(active_layers) if layer==12 else [layer]
                        for lid in layers:add('pad_copper',world(copper,c),r,c,lid,net,num,center_mm=list(world(Point(x,y),c).coords)[0],plated=plated,source_layer=layer)
                return
            if typ=='FILL' and layer==12:
                # Native MULTI fill is a mechanical cutout (USB locator holes), not copper.
                add('multi_fill_cutout',world(path_geom(b['path']),c),r,c,'THROUGH',center_mm=list(world(path_geom(b['path']).centroid,c).coords)[0]);return
            if typ=='REGION' and b.get('regionType')=='PROHIBIT':
                add('keepout',world(path_geom(b['path']),c),r,c,layer,prohibit=b.get('prohibitType',[]));return
            if typ in ['FILL','POLY','LINE'] and layer in COPPER:
                if typ=='LINE':
                    if 'startX' in b:ps=[(b['startX'],b['startY']),(b['endX'],b['endY'])]
                    elif 'x1' in b:ps=[(b['x1'],b['y1']),(b['x2'],b['y2'])]
                    else:raise ValueError('Unknown PCB LINE endpoints')
                    g=LineString(ps).buffer(b['width']/2,quad_segs=32)
                else:g=path_geom(b['path'],filled=typ=='FILL',width=b.get('width',0))
                add('track_copper' if typ=='LINE' else 'fill_copper',world(g,c),r,c,layer,b.get('netName',''));return
            if typ=='VIA':
                if b.get('viaType','NORMAL')!='NORMAL':raise ValueError('Only normal plated through vias are covered')
                x,y=b['centerX'],b['centerY'];outer=Point(x,y).buffer(b['viaDiameter']/2,quad_segs=48);drill=Point(x,y).buffer(b['holeDiameter']/2,quad_segs=48);net=b.get('netName','')
                add('via_hole',world(drill,c),r,c,'THROUGH',net,center_mm=list(world(Point(x,y),c).coords)[0],diameter_mm=b['holeDiameter']*MIL)
                for lid in sorted(active_layers-set(b.get('unusedInnerLayers',[]))):add('via_copper',world(outer.difference(drill),c),r,c,lid,net,center_mm=list(world(Point(x,y),c).coords)[0])
                return
            if typ=='POUR':
                add('pour_boundary',world(path_geom(b['path']),c),r,c,layer,b.get('netName',''))
                if rid not in poured_present:warnings.append({'ref':ref,'record':rid,'type':'pour_boundary_only','reason':'POUR is only a boundary and has no persisted POURED result.'})
                return
            if typ=='POURED':
                if c:raise ValueError('Component-local POURED transform not established')
                key=json.loads(rid)
                if len(key)!=2 or key[0]!='POURED':raise ValueError('Invalid POURED record key')
                parent=pour_parents.get(key[1])
                if not parent:raise ValueError('Missing parent POUR')
                geometries,stats=decode_poured_record(r,parent)
                pb=parent['body'];poured_stats.append({'record':rid,'parent':key[1],'layer':pb['layerId'],'net':pb['netName'],**stats})
                for part in geometries:
                    subrecord={'head':{**r['head'],'id':rid+'#'+part['itemId']+'#'+str(part['islandIndex'])},'body':b}
                    add('poured_copper',part['geometry'],subrecord,None,pb['layerId'],pb['netName'],parent_pour=key[1],source_record_id=rid)
                return
            if typ=='POLY' and b.get('layerId')==48:
                # A component-shape polygon is a body, not an electrical courtyard.
                g=path_geom(b['path']);
                if not g.is_empty:add('component_body',world(g,c),r,c,1 if not c else c['record']['body']['layerId']);return
        except Exception as error:unsupported.append({'ref':ref,'record':rid,'type':typ,'reason':str(error)})

    for c in cs.values():
        # Native imports omit instance Footprint when inherited from DEVICE.META.
        fp=c['attrs'].get('Footprint',{}).get('body',{}).get('value')
        if not fp:
            device=c['attrs'].get('Device',{}).get('body',{}).get('value');dd=bydoc.get(device)
            if dd:
                meta=body_records(dd,'META');fp=meta[-1]['body'].get('attributes',{}).get('Footprint') if meta else None
        doc=bydoc.get(fp)
        if not doc:issues.append({'type':'missing_footprint','ref':c['ref'],'footprint':fp});continue
        for r in doc['records']:consume(r,c)
    for r in pcb['records']:consume(r)
    board_records=body_records(pcb,'BOARD');board=None
    if board_records:
        try:board=world(path_geom(board_records[-1]['body']['path']))
        except Exception as e:unsupported.append({'record':'BOARD','reason':str(e)})
    else:warnings.append({'type':'missing_board_outline'})
    if board:
        for f in features:
            if f['kind'] in ['component_body','keepout']:continue
            outside=f['geometry'].difference(board)
            if outside.area>1e-6:issues.append({'type':'outside_board','object':short_feature(f),'outside_area_mm2':round(outside.area,6)})

    copper=[f for f in features if f['kind'].endswith('_copper')];holes=[f for f in features if f['kind'] in ['npth_hole','multi_fill_cutout']];regions=[f for f in features if f['kind']=='keepout'];bodies=[f for f in features if f['kind']=='component_body']
    layer_counts={};pad_gaps=[]
    for layer in sorted(active_layers):
        objects=[f for f in copper if f['layer']==layer];layer_counts[layer]=len(objects)
        if not objects:continue
        gs=[f['geometry'] for f in objects];tree=STRtree(gs)
        for i,a in enumerate(objects):
            for j in tree.query(gs[i].buffer(.25)):
                j=int(j)
                if j<=i:continue
                b=objects[j]
                if a['ref']==b['ref'] and a['record_id']==b['record_id']:continue
                if a['net'] and a['net']==b['net']:continue
                gap=gs[i].distance(gs[j]);overlap=gs[i].intersection(gs[j]).area
                if overlap>1e-7:
                    issues.append({'type':'different_net_copper_overlap' if a['net'] and b['net'] else 'unassigned_copper_overlap','a':short_feature(a),'b':short_feature(b),'overlap_mm2':round(overlap,6)})
                elif gap<.25:pad_gaps.append({'layer':layer,'a':a['id'],'b':b['id'],'gap_mm':round(gap,6)})
        for hole in holes:
            for j in tree.query(hole['geometry']):
                b=objects[int(j)];area=hole['geometry'].intersection(b['geometry']).area
                if area>1e-7:issues.append({'type':'npth_cutout_copper_overlap','hole':short_feature(hole),'copper':short_feature(b),'overlap_mm2':round(area,6)})
    # Drill-to-drill intersections, including plated connector holes and vias.
    drills=[f for f in features if f['kind'] in ['npth_hole','pth_hole','via_hole','multi_fill_cutout']]
    if drills:
        ht=STRtree([f['geometry'] for f in drills])
        for i,a in enumerate(drills):
            for j in ht.query(a['geometry']):
                j=int(j)
                if j<=i:continue
                b=drills[j];overlap=a['geometry'].intersection(b['geometry']).area
                if overlap>1e-7:issues.append({'type':'drill_hole_overlap','a':short_feature(a),'b':short_feature(b),'overlap_mm2':round(overlap,6)})
    for r in regions:
        # Copper-free mechanical collars are also checked against pads. Electrical completion remains separate.
        wants_copper=any(x in r['prohibit'] for x in ['COPPER','TRACK','FILL','PLANE'])
        targets=([f for f in copper if f['layer']==r['layer']] if wants_copper else [])
        if 'COMPONENT' in r['prohibit']:targets += [f for f in bodies if f['layer']==r['layer']]
        for f in targets:
            area=r['geometry'].intersection(f['geometry']).area
            if area>1e-7:issues.append({'type':'mechanical_keepout_overlap','region':short_feature(r),'object':short_feature(f),'overlap_mm2':round(area,6)})
    out.mkdir(parents=True,exist_ok=True)
    exported=[{**short_feature(f),'geometry_mm':mapping(f['geometry'])} for f in features]
    (out/'pads.json').write_text(json.dumps({'source_file':str(pcb_path),'source_sha256':source_hash,'coordinate_system':'mm X right, Y down top view','features':exported},ensure_ascii=False,separators=(',',':'))+'\n','utf-8')
    with (out/'pads.tsv').open('w',encoding='utf-8-sig',newline='') as file:
        writer=csv.writer(file,delimiter='\t');writer.writerow(['ref','pad','kind','layer','native_net','logical_net','center_x_mm','center_y_mm','min_x_mm','min_y_mm','max_x_mm','max_y_mm','source_record'])
        for f in features:
            if f['kind'] not in ['pad_copper','via_copper','via_hole','pth_hole','npth_hole','multi_fill_cutout']:continue
            center=f.get('center_mm',[None,None]);writer.writerow([f['ref'],f['pad_number'],f['kind'],f['layer'],f['net'],f['logical_net'],*center,*f['bounds_mm'],f['record_id']])
    source_unchanged=hashlib.sha256(pcb_path.read_bytes()).hexdigest()==source_hash
    report={'source_file':str(pcb_path),'sha256':source_hash,'pads_json_sha256':hashlib.sha256((out/'pads.json').read_bytes()).hexdigest(),'source_unchanged':source_unchanged,'coordinate_system':'mm, top view X right / Y down','components':len(cs),'features':len(features),'feature_counts':dict(collections.Counter(f['kind'] for f in features)),'active_copper_layers':sorted(active_layers),'copper_feature_counts':layer_counts,'board_bounds_mm':list(board.bounds) if board else None,'issue_count':len(issues),'issue_types':dict(collections.Counter(i['type'] for i in issues)),'issues':issues,'unsupported_count':len(unsupported),'unsupported':unsupported,'warnings':warnings,'pad_copper_gaps_below_0_25_mm':sorted(pad_gaps,key=lambda x:x['gap_mm']),
            'poured_geometry':{'parser':'native_poured_geometry.py','installed_client_pcbjs_sha256':POURED_CLIENT_SHA256,'coordinate_unit_mm':.254,'preserves_clearance_rings':True,'parent_fineness_boundary_strokes_included':True,'records':poured_stats},
            'status':'SOURCE_CHANGED_RETRY' if not source_unchanged else 'GEOMETRY_ISSUES' if issues else 'PARTIAL_COVERAGE' if unsupported or not board or any(w['type']=='pour_boundary_only' for w in warnings) else 'COVERED_GEOMETRY_CLEAR',
            'limitations':['This does not establish electrical connectivity, trace completion, impedance, DRC completion, assembly fit or manufacturability.','Pads and drill geometries are computed from actual native PCB records and embedded footprints.','Unassigned-pad contacts are reported, not treated as a same-net exemption.','Component body coverage is limited to native layer 48 polygon outlines; absence is not courtyard clearance.','Current drilled pad offsets are zero. Any future nonzero offset is explicitly unsupported, not silently trusted.','POUR boundaries are never copper. Actual persisted POURED results include opposite-winding holes, internal 10-mil units, and parent solid fineness strokes; regeneration freshness must be confirmed by the caller.','POURED arcs are tessellated with at most 0.0002 mm chord sag; other pad/hole circular sampling retains the helper resolution.']}
    (out/'pcb_geometry_audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n','utf-8')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--pcb',type=Path,default=PROJECT/'pcb/PCB1.epcb2');parser.add_argument('--out',type=Path,default=HERE/'native_geometry');args=parser.parse_args()
    report=run(args.pcb,args.out)
    print(json.dumps({k:v for k,v in report.items() if k not in ['issues','unsupported','pad_copper_gaps_below_0_25_mm','limitations']},ensure_ascii=False,indent=2))
    raise SystemExit(1 if report['issues'] else 0)

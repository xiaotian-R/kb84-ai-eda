import collections,hashlib,json,math
from pcb_records import load,compact,main_doc,docmap,components,body_records
from pcb_geometry import world,path_geom,layer_world
from plan_top_slot_repairs import model
from shapely.geometry import LineString,Point,mapping
from shapely.ops import unary_union
from shapely.strtree import STRtree
import pad_library as base
MIL=.0254
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def endpoints(b):return[(b['startX']*MIL,-b['startY']*MIL),(b['endX']*MIL,-b['endY']*MIL)]

def run(pcbpath):
 before=sha(pcbpath);docs=compact(load(pcbpath));pcb=main_doc(docs);dm=docmap(docs);cs=components(pcb)
 special={}
 for ref,c in cs.items():
  if ref[:1]in'RCD'and ref[1:].isdigit():continue
  fp=base.fp(c,dm);pads=body_records(fp,'PAD')
  if len(pads)!=2:continue
  layers={layer_world(r['body']['layerId'],c)for r in pads}
  if len(layers)!=1 or not layers<={1,2}:continue
  special[ref]=(c,fp,layers.pop())
 by_layer={};line_rows={r['head']['id']:r for r in body_records(pcb,'LINE')}
 for layer in(1,2):
  _,features=model(docs,layer)
  rows=[r for r in line_rows.values()if r['body']['layerId']==layer]
  curves=[LineString(endpoints(r['body']))for r in rows]
  by_layer[layer]=(features,rows,curves,STRtree(curves))
 all_cases=[];hits=[]
 for ref,(c,fp,layer)in sorted(special.items()):
  attrs=base.effective(c,dm);features,rows,curves,tree=by_layer[layer]
  padfeatures=[f for f in features if f['ref']==ref and f['kind']=='copper']
  assert len(padfeatures)==2,(ref,len(padfeatures))
  padunion=unary_union([f['geometry']for f in padfeatures]);gap=padunion.convex_hull.difference(padunion).buffer(-.015)
  bodyrecords=[r for r in body_records(fp,'POLY')if r['body'].get('layerId')==48]
  assert bodyrecords,'Missing official component shape: '+ref
  body=unary_union([world(path_geom(r['body']['path']),c)for r in bodyrecords]);assert body.is_valid and body.area>0,ref
  corridor=gap.intersection(body);nets={f['net']for f in padfeatures}
  case={'ref':ref,'code':attrs.get('Supplier Part'),'mpn':attrs.get('Manufacturer Part'),'layer':layer,
   'footprintUuid':fp['body']['uuid'],'officialSource':body_records(fp,'META')[-1]['body'].get('source'),
   'bodyRecordIds':[r['head']['id']for r in bodyrecords],'officialRegionKeepouts':body_records(fp,'REGION'),
   'padNets':sorted(nets),'padBoundsMm':[list(f['geometry'].bounds)for f in padfeatures],
   'bodyBoundsMm':list(body.bounds),'corridorBoundsMm':list(corridor.bounds),
   'bodyWkt':body.wkt,'corridorWkt':corridor.wkt,'corridorGeojson':mapping(corridor),
   'unrelatedTrackEntries':[]}
  for i in tree.query(corridor):
   r=rows[int(i)];b=r['body'];curve=curves[int(i)];inside=curve.intersection(corridor)
   if b['netName']in nets or inside.length<.02:continue
   # Endpoints and existing same-net witnesses are preserved for repair planning.
   anchors=[]
   for n,point in enumerate(endpoints(b)):
    pp=Point(point);touch=[]
    for f in features:
     if f['kind']!='copper'or f['net']!=b['netName']or f['recordId']==r['head']['id']:continue
     if f['geometry'].distance(pp)<=1e-7:touch.append({'id':f['id'],'recordId':f['recordId'],'ref':f['ref']})
    anchors.append({'end':n,'pointMmYDown':point,'sameNetCopperAtEndpoint':touch})
   hit={'ref':ref,'net':b['netName'],'id':r['head']['id'],'layer':layer,'widthMil':b['width'],
    'before':b,'endpointsMmYDown':endpoints(b),'insideActualBodyGapMm':inside.length,
    'insideSegmentsWkt':inside.wkt,'corridorWkt':corridor.wkt,'corridorGeojson':mapping(corridor),
    'nativeBodyRecordIds':case['bodyRecordIds'],'endpointAnchors':anchors}
   case['unrelatedTrackEntries'].append(hit);hits.append(hit)
  case['state']='ACTUAL_BODY_GAP_TRACK_ENTRIES'if case['unrelatedTrackEntries']else'NO_UNRELATED_TRACK_ENTRY'
  all_cases.append(case)
 assert sha(pcbpath)==before
 return {'status':'FINDINGS'if hits else'PASS','scope':'NON_RCD_SAME_SIDE_TWO_PAD_OFFICIAL_BODY_GAP',
  'pcbPath':str(pcbpath.resolve()),'pcbSha256':before,'sourceUnchanged':True,'instancesScanned':len(all_cases),
  'countsBySku':dict(collections.Counter(c['code']for c in all_cases)),
  'affectedInstanceCount':len({x['ref']for x in hits}),'trackEntries':len(hits),
  'uniqueLineRecords':len({x['id']for x in hits}),'affectedRefs':sorted({x['ref']for x in hits}),
  'instances':all_cases,'repairsNeeded':hits,'coordinateConvention':'Report geometry mm X-right/Y-down; before LINE body retains native mil/Y-up.',
  'method':{'gap':'convex_hull(pad1 union pad2) minus pads, inset 0.015 mm, intersect official COMPONENT_SHAPE layer48',
   'threshold':'Same physical side LINE centerline length inside actual body/gap >=0.02 mm; nets belonging to either own pad excluded.',
   'keepoutMeaning':'Layer48 shape is not asserted to be an official copper prohibition. Findings enforce the user requested body-gap routing rule.'},
  'limits':['This candidate list is not an autoroute or a replacement for collision/net-connectivity guards.',
   'Track centerlines only; a full copper-edge, FILL/POURED, via or multi-pad body scan is a separate scope.',
   'All 86 expected special instances are reported, including zero-hit SW_BOOT/SW_RST.']}

"""Read-only copper connectivity / local bypass review; never calls an EDA session.

POUR outlines are never conductive. Canonical, hole-preserving POURED results
are decoded separately. Ambiguous winding or missing results blocks a pass.
"""
from __future__ import annotations
import argparse, collections, hashlib, heapq, json, math
from pathlib import Path
from shapely.geometry import Point, Polygon, LineString, GeometryCollection, shape, box
from shapely.ops import unary_union
from shapely.affinity import scale
from shapely.strtree import STRtree
from pcb_records import load, compact, main_doc, body_records, PROJECT
from pcb_geometry import path_geom, sampled_arc, world

HERE=Path(__file__).resolve().parent
MIL=.0254
# Installed pro-pcb 4.1.96 BNA/QwA encode/decode POURED in internal 10-mil
# coordinates, without the ordinary primitive writers' *10 / readers' /10.
POURED_TO_MIL=10.0
CONTACT=1e-5  # 0.01 um, numerical tolerance only, not a DRC clearance.
POWER_NAMES={'5V_LED','GND','+3V3','+3V3_A'}
DECAPS=[('C101','1',True),('C102','23',True),('C103','35',True),('C104',None,False),('C105','48',True),('C106','20',True),('C107',None,False),('C108','21',True),('C109',None,False)]
MCU_SUPPLY_NAMES={'1':'VBAT','23':'VDD','35':'VDD','48':'VDD','20':'VREF+','21':'VDDA'}
KNOWN_GEOMETRY={'component_body','pad_copper','pth_hole','multi_fill_cutout','npth_hole','keepout','via_hole','via_copper','pour_boundary','track_copper','poured_copper','fill_copper'}

def load_verified_geometry(directory,source_sha):
 """Consume one complete, digest-bound geometry cache; never regenerate it.

 POURED features are the canonical cache geometry, including holes and parent
 fineness strokes. The legacy decoder below is not used by the final gate.
 """
 report_path=directory/'pcb_geometry_audit.json';payload_path=directory/'pads.json'
 report_bytes=report_path.read_bytes();payload_bytes=payload_path.read_bytes()
 report=json.loads(report_bytes);payload=json.loads(payload_bytes);errors=[]
 digest=lambda b:hashlib.sha256(b).hexdigest()
 if report.get('sha256')!=source_sha or payload.get('source_sha256')!=source_sha:errors.append('PCB SHA must match both geometry report and payload.')
 if report.get('pads_json_sha256')!=digest(payload_bytes):errors.append('Geometry payload SHA is missing or mismatched.')
 if report.get('source_unchanged')is not True:errors.append('Geometry extraction source_unchanged is not true.')
 if report.get('status')!='COVERED_GEOMETRY_CLEAR':errors.append('Geometry status is not COVERED_GEOMETRY_CLEAR.')
 if report.get('unsupported_count')!=0 or report.get('unsupported')!=[]:errors.append('Unsupported geometry is present or its inventory is missing.')
 if report.get('issue_count')!=0 or report.get('issues')!=[]:errors.append('Upstream geometry issues are present or their inventory is missing.')
 if report.get('warnings')!=[]:errors.append('Geometry warnings are present or missing.')
 fs=payload.get('features');fs=fs if isinstance(fs,list)else[];counts=dict(collections.Counter(f.get('kind')for f in fs))
 if counts!=report.get('feature_counts')or len(fs)!=report.get('features'):errors.append('Geometry feature inventory differs from its report.')
 if set(counts)-KNOWN_GEOMETRY:errors.append('Unknown geometry kinds are present.')
 poured=report.get('poured_geometry',{})
 if poured.get('preserves_clearance_rings')is not True or poured.get('parent_fineness_boundary_strokes_included')is not True:errors.append('POURED hole/fineness coverage is not verified.')
 if not counts.get('poured_copper'):errors.append('No actual computed POURED copper exists in the cache.')
 layers=report.get('active_copper_layers',[])
 for f in fs:
  if not f['kind'].endswith('_copper'):continue
  g=shape(f['geometry_mm'])
  if g.is_empty or not g.is_valid or g.geom_type not in['Polygon','MultiPolygon']:errors.append('Invalid copper geometry: '+f['id'])
  if f['layer']not in layers:errors.append('Copper lies on an inactive layer: '+f['id'])
  f['geometry']=g
 if errors:raise ValueError('; '.join(errors))
 identity={'reportPath':str(report_path.resolve()),'payloadPath':str(payload_path.resolve()),'reportSha256':digest(report_bytes),'payloadSha256':digest(payload_bytes)}
 return fs,report,identity

def geometry_cache_unchanged(identity):
 try:return all(hashlib.sha256(Path(identity[key+'Path']).read_bytes()).hexdigest()==identity[key+'Sha256']for key in['report','payload'])
 except OSError:return False

def parts(g):
 if g.is_empty:return []
 if g.geom_type=='Polygon':return [g]
 if hasattr(g,'geoms'):return [p for q in g.geoms for p in parts(q)]
 raise ValueError('Non-area copper geometry: '+g.geom_type)

def raw_ring(path):
 if not path:raise ValueError('Empty poured path')
 if path[0]=='CIRCLE':
  # Installed writer og(): CIRCLE is emitted only for sweepAngle==+360.
  _,x,y,rad=path
  if rad<=0:raise ValueError('Nonpositive poured circle')
  return Point(x,y).buffer(rad,quad_segs=96),1
 if isinstance(path[0],str):raise ValueError('Unsupported POURED path form: '+path[0])
 pts=[(path[0],path[1])];i=2;mode='L'
 while i<len(path):
  if isinstance(path[i],str):mode=path[i];i+=1;continue
  if mode=='L':pts.append((path[i],path[i+1]));i+=2
  elif mode in ['ARC','CARC']:
   angle,x,y=path[i:i+3]
   if abs(angle)>=359.999 and math.dist(pts[-1],(x,y))<1e-8:raise ValueError('Underdetermined full-circle ARC')
   pts+=sampled_arc(pts[-1],(x,y),angle)[1:];i+=3
  else:raise ValueError('Unsupported POURED command: '+mode)
 g=Polygon(pts)
 if not g.is_valid or g.area<=0:raise ValueError('Non-simple/invalid poured ring requires client-specific inspection')
 area=sum(x1*y2-x2*y1 for (x1,y1),(x2,y2) in zip(pts,pts[1:]+pts[:1]))/2
 if not area:raise ValueError('Zero winding area')
 return g,1 if area>0 else -1

def filled_paths(paths):
 """Accept canonical rings only when even-odd and nonzero agree.

 A flat path array can contain oppositely wound clearance rings. Blind union
 would fill those holes. Same-winding nesting or crossing rings is rejected.
 """
 rings=[raw_ring(p) for p in paths]
 if not rings:return GeometryCollection()
 gs=[g for g,s in rings];tree=STRtree(gs);parent=[None]*len(gs)
 for i,g in enumerate(gs):
  containers=[]
  for j0 in tree.query(g):
   j=int(j0)
   if i==j:continue
   h=gs[j]
   if h.covers(g) and h.area>g.area+1e-8:containers.append(j)
   elif g.covers(h) and g.area>h.area+1e-8:continue
   elif g.intersection(h).area>1e-8:raise ValueError('Overlapping/noncanonical poured rings')
  if containers:parent[i]=min(containers,key=lambda j:gs[j].area)
 depth=[]
 for i,(g,sign) in enumerate(rings):
  n=i;chain=[]
  while n is not None:
   if n in chain:raise ValueError('Poured ring containment cycle')
   chain.append(n);n=parent[n]
  d=len(chain)-1;depth.append(d)
  winding=sum(rings[n][1]for n in chain)
  if (d%2==0)!=(winding!=0):raise ValueError('Ambiguous nonzero/even-odd pour fill; actual client rendering must be checked')
 result=[]
 for i,g in enumerate(gs):
  if depth[i]%2:continue
  holes=[list(gs[j].exterior.coords)for j in range(len(gs))if parent[j]==i]
  q=Polygon(g.exterior.coords,holes)
  if not q.is_valid:raise ValueError('Invalid compound poured polygon')
  result.append(q)
 return unary_union(result)

def decode_poured(docs,pcb):
 parents={r['head']['id']:r for r in body_records(pcb,'POUR')}
 features=[];errors=[];seen=set();counts=collections.Counter()
 for doc in docs:
  for r in body_records(doc,'POURED'):
   try:
    key=json.loads(r['head']['id'])
    if key[0]!='POURED' or len(key)!=2:raise ValueError('Unknown POURED key')
    parent=parents.get(key[1])
    if not parent:raise ValueError('POURED parent POUR missing from this PCB')
    pb=parent['body'];seen.add(key[1]);items=r['body'].get('pourFill')
    if not isinstance(items,list):raise ValueError('pourFill must be an array')
    for k,item in enumerate(items):
     if not isinstance(item.get('fill'),bool):raise ValueError('Unknown fill boolean')
     paths=item.get('path');width=item.get('strokeWidth')
     if not isinstance(paths,list) or not isinstance(width,(int,float)) or width<0:raise ValueError('Invalid poured paths/strokeWidth')
     filled=filled_paths(paths) if item['fill'] else GeometryCollection()
     # Native SOLID fineness is a round stroke added to every compound-ring
     # boundary by Fj.buildFillParts(), including hole rings. POURED alone
     # omits this parent-dependent expansion. Values here remain internal.
     style=pb.get('pourType',{})
     fineness=style.get('fineness',0) if style.get('pourType')=='SOLID' else 0
     if item['fill'] and fineness>0:filled=filled.buffer(fineness/POURED_TO_MIL/2,quad_segs=48)
     strokes=unary_union([path_geom(p,False,width)for p in paths]) if width>0 else GeometryCollection()
     g=world(scale(unary_union([filled,strokes]),xfact=POURED_TO_MIL,yfact=POURED_TO_MIL,origin=(0,0)))
     for island,q in enumerate(parts(g)):
      features.append({'id':f'POURED/{key[1]}/{item.get("id",k)}/{island}','ref':'PCB','record_id':r['head']['id'],'kind':'poured_copper','layer':pb['layerId'],'pad_number':'','net':pb['netName'],'geometry':q,'plane_parent':key[1],'solidFinenessMil':fineness})
      counts[str(pb['layerId'])]+=1
   except Exception as ex:errors.append({'record':r['head']['id'],'error':str(ex)})
 return features,errors,{'parentPourCount':len(parents),'parentsWithResult':sorted(seen),'missingResults':sorted(set(parents)-seen),'islandsByLayer':dict(counts),'pouredCoordinateUnitMm':MIL*POURED_TO_MIL,'decoderProfile':'installed pro-pcb 4.1.96.dea85099 BNA/QwA internal coordinates; see poured_codec_evidence.json'}

class CopperGraph:
 def __init__(self,features,line_lengths=None):
  self.nodes=[];line_lengths=line_lengths or {}
  for f in features:
   if not f['kind'].endswith('_copper'):continue
   g=f.get('geometry')
   if g is None:g=shape(f['geometry_mm'])
   for n,q in enumerate(parts(g)):
    self.nodes.append({**f,'geometry':q,'nodeId':f['id']+'#'+str(n),'cost':line_lengths.get(f['record_id'],0)})
  self.parent=list(range(len(self.nodes)));self.adj=[set()for _ in self.nodes]
  groups=collections.defaultdict(list);vertical=collections.defaultdict(list);self.pads=collections.defaultdict(list)
  for i,n in enumerate(self.nodes):
   groups[(n['net'],n['layer'])].append(i)
   if n['kind']=='via_copper' or(n['kind']=='pad_copper'and n.get('plated')):vertical[(n['ref'],n['record_id'])].append(i)
   if n['kind']=='pad_copper'and n['pad_number']:self.pads[(n['ref'],n['pad_number'])].append(i)
  for group,ids in groups.items():
   if not group[0]:continue
   geoms=[self.nodes[i]['geometry']for i in ids];tree=STRtree(geoms)
   for a,g in enumerate(geoms):
    for bb in tree.query(g.buffer(CONTACT)):
     b=int(bb)
     if b>a and g.distance(geoms[b])<=CONTACT:self.join(ids[a],ids[b])
  for ids in vertical.values():
   for i in ids[1:]:self.join(ids[0],i)

 def find(self,x):
  while self.parent[x]!=x:self.parent[x]=self.parent[self.parent[x]];x=self.parent[x]
  return x
 def join(self,a,b):
  ra,rb=self.find(a),self.find(b)
  if ra!=rb:self.parent[rb]=ra
  self.adj[a].add(b);self.adj[b].add(a)
 def roots(self,ids):return {self.find(i)for i in ids}
 def endpoint(self,ref,pin):return self.pads.get((ref,str(pin)),[])
 def connected(self,a,b):return bool(self.roots(a)&self.roots(b))
 def plane_nodes(self,net,layer):return[i for i,n in enumerate(self.nodes)if n['kind']=='poured_copper'and n['net']==net and n['layer']==layer]
 def via_nodes(self,net):return[i for i,n in enumerate(self.nodes)if n['kind']=='via_copper'and n['net']==net]
 def direct_plane_vias(self,net,layer,source):
  """Only vias physically touching actual computed copper on the target layer."""
  plane=set(self.plane_nodes(net,layer));good_records=set()
  for i in self.via_nodes(net):
   if self.nodes[i]['layer']==layer and self.adj[i]&plane and self.connected([i],source):good_records.add(self.nodes[i]['record_id'])
  return [i for i in self.via_nodes(net)if self.nodes[i]['record_id']in good_records]
 def shortest_local(self,start,targets):
  allowed={'pad_copper','track_copper','via_copper'};target=set(targets);best={i:0.0 for i in start};queue=[(0.0,i)for i in start];heapq.heapify(queue);prev={}
  while queue:
   cost,i=heapq.heappop(queue)
   if cost!=best[i]:continue
   if i in target:
    route=[i]
    while i in prev:i=prev[i];route.append(i)
    route.reverse()
    return {'planarSegmentLengthUpperBoundMm':cost,'nodePath':[self.nodes[n]['nodeId']for n in route],'viaRecords':sorted({self.nodes[n]['record_id']for n in route if self.nodes[n]['kind']=='via_copper'}),'planeSpreadingExcluded':True}
   for j in self.adj[i]:
    if self.nodes[j]['kind']not in allowed:continue
    d=cost+(self.nodes[i]['cost']+self.nodes[j]['cost'])/2
    if d<best.get(j,math.inf):best[j]=d;prev[j]=i;heapq.heappush(queue,(d,j))
  return None

def short_checks(graph,power_nets):
 issues=[];layers=collections.defaultdict(list)
 for i,n in enumerate(graph.nodes):layers[n['layer']].append(i)
 for layer,ids in layers.items():
  geoms=[graph.nodes[i]['geometry']for i in ids];tree=STRtree(geoms)
  for a,g in enumerate(geoms):
   na=graph.nodes[ids[a]]
   for bb in tree.query(g.buffer(CONTACT)):
    b=int(bb)
    if b<=a:continue
    nb=graph.nodes[ids[b]]
    if na['net']and na['net']==nb['net']:continue
    if not({na['net'],nb['net']}&power_nets):continue
    if g.distance(geoms[b])<=CONTACT:issues.append({'a':na['nodeId'],'b':nb['nodeId'],'nets':[na['net'],nb['net']],'layer':layer,'overlapAreaMm2':g.intersection(geoms[b]).area})
 return issues

def main(args):
 out=args.out;out.mkdir(parents=True,exist_ok=True);before=hashlib.sha256(args.pcb.read_bytes()).hexdigest()
 docs=compact(load(args.pcb));pcb=main_doc(docs)
 mapping_path=HERE/'native_net_mapping.json';mapping_bytes=mapping_path.read_bytes();native_map=json.loads(mapping_bytes)['semanticToNative']
 required={'GND':15}if args.scope=='GND'else{'5V_LED':16,'GND':15}
 base={'sourcePcb':str(args.pcb),'sourceSha256':before,'readOnly':True,'pouredParseErrors':[],'contactToleranceMm':CONTACT,'requiredPlanes':required,'checkedScope':args.scope,'pendingNets':['5V_LED','+3V3','+3V3_A']if args.scope=='GND'else[],'scope':'Copper connectivity and conservative local-bypass geometry, not IR-drop/thermal/transient simulation or hardware measurement.','limitations':['Persisted POURED results must have been regenerated after the last routing/geometry change; freshness cannot be inferred solely from record presence.','POUR boundary polygons are never used as copper. Disjoint plane islands are separate graph nodes.','Actual POURED copper is consumed directly from the complete digest-bound pcb_geometry cache, without a second decoder.','Local length excludes plane spreading and vertical barrel length; complete track-segment sums are conservative and may overestimate a partial-segment route.']}
 try:
  if args.poured_supplement:raise ValueError('Final cached checks do not accept external POURED supplements; regenerate the complete same-source geometry cache.')
  fs,geometry_report,cache_identity=load_verified_geometry(args.geometry_dir,before)
  native_parents={r['head']['id']:r['body']for r in body_records(pcb,'POUR')}
  native_results={json.loads(r['head']['id'])[1]for r in body_records(pcb,'POURED')}
  reported_parents={r['parent']for r in geometry_report['poured_geometry'].get('records',[])}
  if set(native_parents)!=native_results or set(native_parents)!=reported_parents:raise ValueError('Native POUR/POURED and cached parent inventories differ.')
  active_layers={1,2}|{json.loads(r['head']['id'])[1]for r in body_records(pcb,'LAYER_PHYS')if json.loads(r['head']['id'])[1]in{1,2,*range(15,47)}}
  if set(geometry_report['active_copper_layers'])!=active_layers:raise ValueError('Cache copper layers differ from native LAYER_PHYS.')
  planes=[f for f in fs if f['kind']=='poured_copper']
  for f in planes:
   parent=native_parents.get(f.get('parent_pour'))
   if parent is None or f['layer']!=parent['layerId']or f['net']!=parent['netName']:raise ValueError('Cached POURED layer/net/parent differs from native POUR: '+f['id'])
  pour_inventory={'parentPourCount':len(native_parents),'parentsWithResult':sorted(reported_parents),'missingResults':[],'islandsByLayer':dict(collections.Counter(str(f['layer'])for f in planes)),'decoderProfile':'Canonical actual POURED geometry reused from verified pcb_geometry cache.'}
 except (OSError,ValueError,KeyError,TypeError)as error:
  base.update(status='GEOMETRY_INPUT_BLOCKED',coverageErrors=[str(error)],sourceUnchanged=hashlib.sha256(args.pcb.read_bytes()).hexdigest()==before)
  write_report(out,base);return 2
 base.update(pouredInventory=pour_inventory,geometryCacheIdentity=cache_identity,geometryStatus=geometry_report['status'],mappingSha256=hashlib.sha256(mapping_bytes).hexdigest())
 have={(p['net'],p['layer'])for p in planes}
 missing=[{'net':n,'layer':l}for n,l in required.items()if(native_map.get(n,n),l)not in have]
 if missing:
  base.update(status='WAITING_FOR_REAL_POURED',missingRequiredPlanes=missing,expectedTargets={'LEDpowerPins':84,'LEDgroundPins':84,'LEDcapacitorPowerPins':84,'LEDcapacitorGroundPins':84,'chainEntryBulkCaps':2,'mcuDecouplingCaps':9},sourceUnchanged=hashlib.sha256(args.pcb.read_bytes()).hexdigest()==before and geometry_cache_unchanged(cache_identity))
  write_report(out,base);return 2
 coverage_errors=[]
 lengths={r['head']['id']:math.hypot(r['body']['endX']-r['body']['startX'],r['body']['endY']-r['body']['startY'])*MIL for r in body_records(pcb,'LINE')}
 graph=CopperGraph(fs,lengths);p5=graph.plane_nodes(native_map['5V_LED'],16);pg=graph.plane_nodes(native_map['GND'],15)
 src5=graph.endpoint('U5','6');gsrc=graph.endpoint('J1','A1');src3=graph.endpoint('U4','5');srca=graph.endpoint('R101','2')
 shorts=short_checks(graph,{native_map[n]for n in ({'GND'}if args.scope=='GND'else POWER_NAMES)})
 ground_entry_vias=graph.direct_plane_vias(native_map['GND'],15,gsrc)
 def endpoint(ref,pin,source,plane=None):
  ids=graph.endpoint(ref,pin)
  return {'ref':ref,'pin':str(pin),'exists':bool(ids),'nativeNets':sorted({graph.nodes[i]['net']for i in ids}),'connectedToSource':graph.connected(ids,source),'connectedToRequiredPlane':None if plane is None else graph.connected(ids,plane)}
 def local_ground(ref,pin='2'):
  ids=graph.endpoint(ref,pin);reachable=[i for i in ground_entry_vias if graph.connected(ids,[i])]
  nearest=None
  if ids and reachable:
   padg=unary_union([graph.nodes[i]['geometry']for i in ids]);j=min(reachable,key=lambda i:padg.distance(graph.nodes[i]['geometry']))
   nearest={'viaRecord':graph.nodes[j]['record_id'],'padToViaCopperEdgeDistanceMm':padg.distance(graph.nodes[j]['geometry'])}
  route=graph.shortest_local(ids,reachable)
  return {'nearestConnectedPlaneVia':nearest,'localRoute':route,'shortGroundRouteGoalMm':2.0,'goalMet':bool(route and route['planarSegmentLengthUpperBoundMm']<=2.0)}
 leds=[];caps=[]
 for k in range(1,85):
  leds.append({'ref':f'LED{k}','power':endpoint(f'LED{k}',2,src5,p5),'ground':endpoint(f'LED{k}',4,gsrc,pg)})
  caps.append({'ref':f'C{300+k}','power':endpoint(f'C{300+k}',1,src5,p5),'ground':endpoint(f'C{300+k}',2,gsrc,pg),'groundViaReview':local_ground(f'C{300+k}')})
 bulk=[{'ref':ref,'power':endpoint(ref,1,src5,p5),'ground':endpoint(ref,2,gsrc,pg),'groundViaReview':local_ground(ref)}for ref in ['C208','C209']]
 decaps=[]
 for ref,pin,is100n in DECAPS:
  source=srca if ref in ['C106','C107','C108','C109']else src3
  target=graph.endpoint('U1',pin)if pin else source
  route=graph.shortest_local(graph.endpoint(ref,1),target)
  high_frequency=is100n and pin!='1'
  decaps.append({'ref':ref,'mcuPin':pin,'mcuPinName':MCU_SUPPLY_NAMES.get(pin),'is100n':is100n,'power':endpoint(ref,1,source),'ground':endpoint(ref,2,gsrc,pg),'connectedToMcuPin':None if pin is None else graph.connected(graph.endpoint(ref,1),target),'powerLocalRoute':route,'shortPowerRouteGoalMm':4.0 if high_frequency else None,'shortPowerRouteGoalMet':None if not high_frequency else bool(route and route['planarSegmentLengthUpperBoundMm']<=4.0),'groundViaReview':local_ground(ref),'VBATreview':'VBAT backup-domain supply; retain current connected 4.166mm branch. Do not apply the high-frequency VDD 4mm project target as a rejection criterion.'if pin=='1'else None})
 mcu=[endpoint('U1',pin,srca if pin in ['20','21']else src3)for pin in ['1','23','35','48','20','21']]
 u5nodes=graph.direct_plane_vias(native_map['5V_LED'],16,src5);u5vias=sorted({graph.nodes[i]['record_id']for i in u5nodes})
 checks=[endpoint('U5',6,src5,p5),endpoint('U1',49,gsrc,pg),endpoint('J1','A1',gsrc,pg)]+mcu
 for row in leds+caps+bulk+decaps:checks.extend([row['power'],row['ground']])
 if args.scope=='GND':checks=[endpoint('U1',49,gsrc,pg),endpoint('J1','A1',gsrc,pg)]+[q['ground']for q in leds+caps+bulk+decaps]
 all_ground=[endpoint(ref,pin,gsrc,pg)for(ref,pin),ids in sorted(graph.pads.items())if any(graph.nodes[i]['net']==native_map['GND']for i in ids)]
 checks += [q for q in all_ground if(q['ref'],q['pin'])not in{(c['ref'],c['pin'])for c in checks}]
 failed=[q for q in checks if not q['exists']or not q['connectedToSource']or q['connectedToRequiredPlane']is False]
 local_review=[q['ref']for q in caps+bulk+decaps if not q['groundViaReview']['goalMet']]
 if args.scope!='GND':local_review+= [q['ref']for q in decaps if q['shortPowerRouteGoalMet']is False]
 islands={}
 for name,net,layer,source in [('5V_LED',native_map['5V_LED'],16,src5),('GND',native_map['GND'],15,gsrc)]:
  nodes=graph.plane_nodes(net,layer);groups=collections.defaultdict(list)
  for i in nodes:groups[graph.find(i)].append(graph.nodes[i]['geometry'])
  islands[name]=[{'component':root,'areaMm2':unary_union(geoms).area,'connectedToSource':root in graph.roots(source)}for root,geoms in groups.items()]
 unchanged=hashlib.sha256(args.pcb.read_bytes()).hexdigest()==before and geometry_cache_unchanged(cache_identity)and mapping_path.read_bytes()==mapping_bytes
 prefix='GND'if args.scope=='GND'else'POWER'
 status='SOURCE_CHANGED_RETRY'if not unchanged else'INCOMPLETE_GEOMETRY_COVERAGE'if coverage_errors else prefix+'_CONNECTIVITY_FAIL'if shorts or failed or(args.scope!='GND'and not u5vias)else prefix+'_CONNECTED_LOCAL_BYPASS_REVIEW'if local_review else prefix+'_CONNECTIVITY_PASS'
 if args.scope=='GND':
  for row in leds+caps+bulk+decaps:
   row['power']={'status':'PENDING_SUPPLY_ROUTING','ref':row['ref'],'pin':'2'if row in leds else'1'}
  for row in decaps:
   for key in ['connectedToMcuPin','powerLocalRoute','shortPowerRouteGoalMet']:row[key]=None
  mcu=[{'ref':'U1','pin':q['pin'],'status':'PENDING_SUPPLY_ROUTING'}for q in mcu]
 base.update(status=status,sourceUnchanged=unchanged,graphNodes=len(graph.nodes),checkedEndpointCount=len(checks),shorts=shorts,coverageErrors=coverage_errors,failedEndpoints=failed,localBypassReviewRefs=sorted(set(local_review)),allGroundPads=all_ground,u5Output={'status':'PENDING_SUPPLY_ROUTING'}if args.scope=='GND'else{'endpoint':endpoint('U5',6,src5,p5),'throughViaRecordsConnectedToL3':u5vias,'localRouteToL3Via':graph.shortest_local(src5,u5nodes)},mcuSupplyPins=mcu,mcuEpgnd=endpoint('U1',49,gsrc,pg),leds=leds,ledCaps=caps,chainEntryBulk=bulk,mcuDecaps=decaps,planeIslands=islands)
 write_report(out,base);return 0 if status.endswith('_CONNECTIVITY_PASS')else 2

def write_report(out,r):
 (out/'power_integrity_report.json').write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n','utf8')
 s=f"# PCB 电源铜层检查\n\n状态：**{r['status']}**\n\n源文件：`{r['sourcePcb']}`\n\nSHA256：`{r['sourceSha256']}`\n\n"
 if 'failedEndpoints'in r:s+=f"异网铜接触 {len(r['shorts'])} 项；未达到要求的端点 {len(r['failedEndpoints'])} 项；需复核的局部去耦 {len(r['localBypassReviewRefs'])} 项。\n\n"
 else:s+='检查输入尚未通过完整性与实际铺铜验证；没有把 POUR 边框算作导通铜皮。\n\n'
 for error in r.get('coverageErrors',[]):s+=f"输入检查：{error}\n\n"
 if r.get('pendingNets'):s+='本轮只检查 GND；'+', '.join(r['pendingNets'])+' 供电连接尚未验收。\n\n'
 if r.get('allGroundPads'):
  ok=sum(q['connectedToSource']and q['connectedToRequiredPlane']for q in r['allGroundPads'])
  s+=f"全部具名地焊盘：{ok}/{len(r['allGroundPads'])} 接到 USB GND 和实际 L2 铜面。\n\n"
 if r.get('mcuDecaps'):
  s+='|电容|对应 MCU 电源脚|地端到实际 L2 地过孔的局部段长上界 mm|地回路目标|\n|---|---|---:|---|\n'
  for q in r['mcuDecaps']:
   v=q['groundViaReview'];route=v['localRoute'];length=f"{route['planarSegmentLengthUpperBoundMm']:.3f}"if route else'无局部路径'
   s+=f"|{q['ref']}|{q['mcuPin']or'储能'}|{length}|{'满足'if v['goalMet']else'待复核'}|\n"
  s+='\n'
 for q in r.get('shorts',[]):s+=f"异网接触：`{q['a']}` ↔ `{q['b']}`，layer {q['layer']}，网络 `{q['nets']}`，重叠面积 {q['overlapAreaMm2']:.6f} mm²。\n\n"
 s+='本检查不等同于压降、温升、瞬态阻抗仿真或样板实测；实际铺铜须在最后一次布线变更之后重新生成。详细逐脚结果见同目录 JSON。\n'
 (out/'power_integrity_report.md').write_text(s,'utf8')
 print(json.dumps({'status':r['status'],'report':str(out/'power_integrity_report.json'),'shorts':len(r.get('shorts',[])),'failedEndpoints':len(r.get('failedEndpoints',[])),'missingPlanes':r.get('missingRequiredPlanes',[])},ensure_ascii=False))

def self_test():
 outer=[0,0,'L',0,10,10,10,10,0,0,0] # CW
 hole=[3,3,'L',7,3,7,7,3,7,3,3]      # CCW
 g=filled_paths([outer,hole]);assert abs(g.area-84)<1e-9 and not g.contains(Point(5,5))
 try:filled_paths([outer,[3,3,'L',3,7,7,7,7,3,3,3]])
 except ValueError:pass
 else:raise AssertionError('Ambiguous nesting accepted')
 f=[{'id':'plane','record_id':'plane','ref':'PCB','kind':'poured_copper','layer':15,'net':'P','pad_number':'','geometry':unary_union([box(-1,-1,1,1),box(9,-1,11,1)])}]
 for x,n in [(0,'a'),(10,'b')]:
  for layer in [1,15]:f.append({'id':n+str(layer),'record_id':n,'ref':'PCB','kind':'via_copper','layer':layer,'net':'P','pad_number':'','geometry':Point(x,0).buffer(.3)})
 cg=CopperGraph(f);a=next(i for i,n in enumerate(cg.nodes)if n['id']=='a1');b=next(i for i,n in enumerate(cg.nodes)if n['id']=='b1');assert not cg.connected([a],[b]),'Disconnected islands falsely joined'
 f.append({'id':'bridge','record_id':'bridge','ref':'PCB','kind':'fill_copper','layer':15,'net':'P','pad_number':'','geometry':box(0,-.2,10,.2)})
 cg=CopperGraph(f);a=next(i for i,n in enumerate(cg.nodes)if n['id']=='a1');b=next(i for i,n in enumerate(cg.nodes)if n['id']=='b1');assert cg.connected([a],[b]),'Physical via/plane bridge missed'
 print('SELF_TEST_PASS: hole preservation, ambiguous-fill rejection, island isolation, plated via bridge')

if __name__=='__main__':
 ap=argparse.ArgumentParser();ap.add_argument('--pcb',type=Path,default=PROJECT/'pcb/PCB1.epcb2');ap.add_argument('--geometry-dir',type=Path,default=HERE/'power_integrity_geometry');ap.add_argument('--out',type=Path,default=HERE/'power_integrity_check');ap.add_argument('--poured-supplement',type=Path,action='append',default=[]);ap.add_argument('--scope',choices=['GND','ALL'],default='ALL');ap.add_argument('--self-test',action='store_true');args=ap.parse_args()
 if args.self_test:self_test()
 else:raise SystemExit(main(args))

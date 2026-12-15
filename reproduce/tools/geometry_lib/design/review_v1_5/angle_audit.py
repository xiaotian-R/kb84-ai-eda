"""Read-only, source-bound planar trace-angle audit for native saved .epcb2.

Noded same-net/same-layer LINE graphs distinguish two-arm bends from branches.
Coincident rays collapse before degree and angle measurement. Pad/via interiors
and copper-only (non-centreline) contacts are separately reported, never hidden.
No GUI/native session is used and the input board is never written.
"""
from __future__ import annotations
import argparse,collections,hashlib,itertools,json,math,sys
from pathlib import Path
from shapely.geometry import Point,LineString,MultiPoint
from shapely.ops import nearest_points
from shapely.strtree import STRtree
from shapely.affinity import rotate,translate
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/'design/pcb_v1'))
from pcb_records import load,compact,main_doc,docmap,components,body_records
from pcb_geometry import primitive_shape,world,layer_world
MIL=.0254;COPPER={1,2,*range(15,47)};EPS=1e-5;ANGLE_EPS=.05

def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def interior(a,b):
 na=math.hypot(*a);nb=math.hypot(*b)
 return math.degrees(math.acos(max(-1,min(1,(a[0]*b[0]+a[1]*b[1])/(na*nb)))))
def cutpoints(g):
 if g.is_empty:return []
 if g.geom_type=='Point':return [tuple(g.coords)[0]]
 if g.geom_type=='LineString':return [tuple(g.coords)[0],tuple(g.coords)[-1]]
 if hasattr(g,'geoms'):return [p for x in g.geoms for p in cutpoints(x)]
 return []
def json_geom(g):return [list(p)for p in g.coords]if g.geom_type=='LineString'else list(g.coords)[0]

class Nodes:
 def __init__(self,tol):self.tol=tol;self.points=[];self.buckets=collections.defaultdict(list)
 def add(self,p):
  k=(math.floor(p[0]/self.tol),math.floor(p[1]/self.tol))
  for dx,dy in itertools.product([-1,0,1],repeat=2):
   for i in self.buckets[(k[0]+dx,k[1]+dy)]:
    if math.dist(p,self.points[i])<=self.tol:return i
  i=len(self.points);self.points.append(tuple(p));self.buckets[k].append(i);return i

def node_group(tracks,tol=EPS):
 """Exact intersections/overlap endpoints first; tolerance is numerical only."""
 cuts=[[0.,t['g'].length]for t in tracks];tree=STRtree([t['g']for t in tracks]);overlaps=[];contacts=[];maximum_width=max((t['widthMm']for t in tracks),default=0)
 for i,t in enumerate(tracks):
  for jj in tree.query(t['g'].buffer(max((t['widthMm']+maximum_width)/2,tol))):
   j=int(jj)
   if j<=i:continue
   q=tracks[j];inter=t['g'].intersection(q['g'])
   points=cutpoints(inter)
   if inter.length>tol:
    overlaps.append({'ids':[t['id'],q['id']],'lengthMm':inter.length,'atMm':list(inter.centroid.coords)[0],'endsMm':points,'sameDirectionEndpoint':False})
   for p in points:
    cuts[i].append(t['g'].project(Point(p)));cuts[j].append(q['g'].project(Point(p)))
   # Raw coordinates differ by a few nm after client save; do not use copper
   # width as a graph snapping tolerance.
   if inter.is_empty and t['g'].distance(q['g'])<=tol:
    a,b=nearest_points(t['g'],q['g']);cuts[i].append(t['g'].project(a));cuts[j].append(q['g'].project(b))
   elif inter.is_empty and t['g'].distance(q['g'])<(t['widthMm']+q['widthMm'])/2-tol:
    a,b=nearest_points(t['g'],q['g']);angle=interior((t['b'][0]-t['a'][0],t['b'][1]-t['a'][1]),(q['b'][0]-q['a'][0],q['b'][1]-q['a'][1]));angle=min(angle,180-angle)
    contacts.append({'ids':[t['id'],q['id']],'atMm':[(a.x+b.x)/2,(a.y+b.y)/2],'centerlineGapMm':a.distance(b),'axisAngleDeg':angle,'kind':'parallel_copper_overlap'if angle<ANGLE_EPS else'offset_copper_contact','nearestPointsMm':[[a.x,a.y],[b.x,b.y]]})
 nodes=Nodes(tol);edges={};incident=collections.defaultdict(list)
 for i,t in enumerate(tracks):
  distances=[]
  for d in sorted(cuts[i]):
   if not distances or d-distances[-1]>tol:distances.append(d)
  for d0,d1 in zip(distances,distances[1:]):
   a=nodes.add(tuple(t['g'].interpolate(d0).coords)[0]);b=nodes.add(tuple(t['g'].interpolate(d1).coords)[0])
   if a==b:continue
   key=tuple(sorted([a,b]));e=edges.setdefault(key,{'nodes':key,'ids':set(),'widthMm':0});e['ids'].add(t['id']);e['widthMm']=max(e['widthMm'],t['widthMm'])
 for e in edges.values():
  for a,b in [e['nodes'],e['nodes'][::-1]]:incident[a].append({'other':b,'ids':sorted(e['ids']),'widthMm':e['widthMm']})
 return nodes,edges,incident,overlaps,contacts

def anchors_from_board(docs,active):
 pcb=main_doc(docs);dm=docmap(docs);cs=components(pcb);nets={tuple(json.loads(r['head']['id'])[1:]):r['body']['padNet']for r in body_records(pcb,'PAD_NET')};out=[];unsupported=[]
 for c in cs.values():
  fp=dm[c['attrs']['Footprint']['body']['value']]
  for r in body_records(fp,'PAD'):
   b=r['body'];num=str(b.get('num',''));net=nets.get((c['id'],num,r['head']['id']),'');layer=layer_world(b['layerId'],c)
   if not net or layer==12 and not b.get('plated'):continue
   if layer not in active and layer!=12:continue
   try:
    g=world(translate(rotate(primitive_shape(b['defaultPad']),b.get('padAngle',0),origin=(0,0)),b['centerX'],b['centerY']),c)
   except Exception as e:unsupported.append({'ref':c['ref'],'id':r['head']['id'],'reason':str(e)});continue
   for lid in active if layer==12 else[layer]:out.append({'id':c['id']+r['head']['id'],'ref':c['ref'],'pin':num,'net':net,'layer':lid,'kind':'pad','g':g})
 for r in body_records(pcb,'VIA'):
  b=r['body'];g=Point(b['centerX']*MIL,-b['centerY']*MIL).buffer(b['viaDiameter']*MIL/2,quad_segs=64)
  for lid in active-set(b.get('unusedInnerLayers',[])):out.append({'id':r['head']['id'],'ref':'VIA','pin':'','net':b['netName'],'layer':lid,'kind':'via','g':g})
 return out,unsupported

def classify(tracks,anchors,tol=EPS):
 grouped=collections.defaultdict(list);a_by=collections.defaultdict(list)
 for t in tracks:grouped[(t['layer'],t['net'])].append(t)
 for a in anchors:a_by[(a['layer'],a['net'])].append(a)
 result={'violations':[],'branches':[],'embeddedTurns':[],'acceptableBends':[],'straightNodes':0,'endNodes':0,'overlaps':[],'copperOnlyContacts':[],'legacySameDirectionPairs':[]}
 allpads=[a for a in anchors if a['kind']=='pad'];ptree=STRtree([a['g']for a in allpads])if allpads else None
 def nearby(p):
  if ptree is None:return []
  g=Point(p);ids=ptree.query(g.buffer(5));nearest=sorted([(g.distance(allpads[int(i)]['g']),allpads[int(i)])for i in ids],key=lambda x:x[0])[:4]
  return [{'ref':a['ref'],'pin':a['pin'],'distanceMm':d}for d,a in nearest]
 for (layer,net),ts in sorted(grouped.items()):
  aa=a_by[(layer,net)];atree=STRtree([a['g']for a in aa])if aa else None
  def anchored(p):
   if atree is None:return []
   g=Point(p);return [{k:a[k]for k in ['id','ref','pin','kind']}for i in atree.query(g.buffer(tol))if(a:=aa[int(i)])['g'].distance(g)<=tol]
  nodes,edges,incident,overlaps,contacts=node_group(ts,tol)
  tracknodes=collections.defaultdict(set)
  for nid,rays in incident.items():
   for arm in rays:
    for ident in arm['ids']:tracknodes[ident].add(nid)
  def local_path(c):
   """Prove an offset overlap is a byproduct of an already noded local bend."""
   ids=c['ids'];byid={t['id']:t for t in ts};radius=3*(byid[ids[0]]['widthMm']+byid[ids[1]]['widthMm']);p=c['atMm']
   allowed={n for n in incident if math.dist(nodes.points[n],p)<=radius}
   starts=tracknodes[ids[0]]&allowed;goals=tracknodes[ids[1]]&allowed;queue=collections.deque((n,[],0.)for n in starts);seen=set(starts)
   while queue:
    n,path,length=queue.popleft()
    if n in goals:return {'edgeIds':path,'lengthMm':length,'maximumRadiusMm':radius}
    for arm in incident[n]:
     z=arm['other'];step=math.dist(nodes.points[n],nodes.points[z])
     if z in allowed and z not in seen and length+step<=2*radius:
      seen.add(z);queue.append((z,path+[arm['ids']],length+step))
   return None
  # Reproduce the original endpoint-pair definition, without calling it a U-turn.
  rawends=collections.defaultdict(list)
  for t in ts:
   for p,q in [(t['a'],t['b']),(t['b'],t['a'])]:rawends[tuple(round(x/MIL,3)for x in p)].append((t,p,q))
  for items in rawends.values():
   if len(items)!=2:continue
   (t,p,q),(u,v,w)=items;angle=interior((q[0]-p[0],q[1]-p[1]),(w[0]-v[0],w[1]-v[1]))
   if angle<ANGLE_EPS:
    overlap=t['g'].intersection(u['g']);result['legacySameDirectionPairs'].append({'layer':layer,'net':net,'ids':[t['id'],u['id']],'atMm':list(p),'angleDeg':angle,'overlapLengthMm':overlap.length,'overlapWithinAnchorCopper':any(a['g'].buffer(tol).covers(overlap)for a in aa),'classification':'overlapping_same_ray_not_directional_backtracking'if overlap.length>tol else'near_coincident_same_ray','anchors':anchored(p),'nearbyPads':nearby(p)})
  for o in overlaps:result['overlaps'].append({'layer':layer,'net':net,**o,'anchors':anchored(o['atMm']),'nearbyPads':nearby(o['atMm'])})
  for c in contacts:
   witness=local_path(c)if c['kind']=='offset_copper_contact'else None
   ts_by_id={t['id']:t for t in ts};pair=[ts_by_id[i]for i in c['ids']];common=[]
   for a in aa:
    if a['g'].distance(Point(c['atMm']))>sum(t['widthMm']for t in pair):continue
    if all(t['g'].buffer(t['widthMm']/2).intersects(a['g'])for t in pair):common.append({k:a[k]for k in ['id','ref','pin','kind']})
   result['copperOnlyContacts'].append({'layer':layer,'net':net,**c,'classification':'local_bend_envelope_overlap'if witness else'same_terminal_fanout_overlap'if common else c['kind'],'localNodedPathWitness':witness,'commonTerminalAnchors':common,'anchors':anchored(c['atMm']),'nearbyPads':nearby(c['atMm'])})
  for nid,rays in incident.items():
   p=nodes.points[nid];ar=anchored(p);arms=[]
   for r in rays:
    q=nodes.points[r['other']];v=(q[0]-p[0],q[1]-p[1]);angle=math.degrees(math.atan2(v[1],v[0]))%360
    same=next((x for x in arms if abs((x['directionDeg']-angle+180)%360-180)<ANGLE_EPS and abs(math.sin(math.radians(x['directionDeg']-angle)))*min(x['lengthMm'],math.hypot(*v))<=tol),None)
    if same:same['ids']=sorted(set(same['ids'])|set(r['ids']));same['lengthMm']=max(same['lengthMm'],math.hypot(*v))
    else:arms.append({'directionDeg':angle,'vector':v,'ids':r['ids'],'lengthMm':math.hypot(*v),'widthMm':r['widthMm']})
   degree=len(arms)
   if degree<=1:result['endNodes']+=1;continue
   item={'layer':layer,'net':net,'atMm':list(p),'degree':degree,'ids':sorted({i for a in arms for i in a['ids']}),'arms':[{k:v for k,v in a.items()if k!='vector'}for a in arms],'anchors':ar}
   if degree==2:
    a=interior(arms[0]['vector'],arms[1]['vector']);item.update(interiorAngleDeg=a,pathDeflectionDeg=180-a)
    if abs(a-180)<ANGLE_EPS:result['straightNodes']+=1;continue
    if ar:item['classification']='pad_embedded_turn'if any(x['kind']=='pad'for x in ar)else'via_embedded_turn';result['embeddedTurns'].append(item)
    elif a<=90+ANGLE_EPS:item.update(classification='acute_two_arm_bend'if a<90-ANGLE_EPS else'right_angle_two_arm_bend',nearbyPads=nearby(p));result['violations'].append(item)
    else:item['classification']='obtuse_two_arm_bend';result['acceptableBends'].append(item)
   else:
    angles=[interior(a['vector'],b['vector'])for a,b in itertools.combinations(arms,2)];item.update(classification='same_net_branch_or_crossing',pairAnglesDeg=sorted(angles),minimumArmAngleDeg=min(angles),hasOpposedThroughArms=any(abs(a-180)<ANGLE_EPS for a in angles),nearbyPads=nearby(p));result['branches'].append(item)
 return result

def audit(source,out):
 before=digest(source);docs=compact(load(source));pcb=main_doc(docs);active={1,2}
 for r in body_records(pcb,'LAYER_PHYS'):
  try:lid=json.loads(r['head']['id'])[1]
  except (ValueError,IndexError):continue
  if lid in COPPER:active.add(lid)
 tracks=[];ignored=collections.Counter();unsupported=[];tiny=[]
 for r in pcb['records']:
  typ=r['head']['type'];b=r['body']
  if typ in ['ARC','POLY']and b.get('layerId')in active and b.get('netName'):unsupported.append({'id':r['head']['id'],'type':typ,'layer':b['layerId'],'reason':'Curved/polyline centreline requires tangent-aware review.'})
  if typ!='LINE':continue
  if b['layerId']not in active:ignored['nonCopperLines']+=1;continue
  if not b.get('netName'):ignored['netlessCopperLines']+=1;continue
  a=(b['startX']*MIL,-b['startY']*MIL);z=(b['endX']*MIL,-b['endY']*MIL);g=LineString([a,z])
  if g.length<=EPS:tiny.append({'id':r['head']['id'],'layer':b['layerId'],'net':b['netName'],'atMm':a,'lengthMm':g.length});continue
  tracks.append({'id':r['head']['id'],'net':b['netName'],'layer':b['layerId'],'a':a,'b':z,'g':g,'widthMm':b['width']*MIL})
 anchors,errors=anchors_from_board(docs,active);unsupported+=errors;result=classify(tracks,anchors)
 unresolved=[c for c in result['copperOnlyContacts']if not c['anchors']and c['kind']=='offset_copper_contact'and not c['localNodedPathWitness']and not c['commonTerminalAnchors']]
 summary={'tracks':len(tracks),'activeCopperLayers':sorted(active),'trueTwoArmViolations':len(result['violations']),'unanchoredObtuseBendsBelow135':sum(x['interiorAngleDeg']<135-ANGLE_EPS for x in result['acceptableBends']),'branchNodes':len(result['branches']),'embeddedTurns':len(result['embeddedTurns']),'acceptableBends':len(result['acceptableBends']),'straightNodes':result['straightNodes'],'collinearOverlapPairs':len(result['overlaps']),'legacySameDirectionPairs':len(result['legacySameDirectionPairs']),'copperOnlyContactPairs':len(result['copperOnlyContacts']),'unanchoredOffsetContactsRequiringReview':len(unresolved),'tinySegments':len(tiny),'unsupported':len(unsupported),**ignored}
 status='FAIL_TRUE_TWO_ARM_TURNS'if result['violations']else'REVIEW_COVERAGE_OR_OFFSET_CONTACTS'if unsupported or unresolved else'PASS_NO_RIGHT_OR_ACUTE_TWO_ARM_TURNS'
 report={'status':status,'source':str(Path(source).resolve()),'sourceSha256':before,'sourceUnchanged':digest(source)==before,'coordinateSystem':'mm; board top view; X right, Y down','method':{'numericContactToleranceMm':EPS,'angleToleranceDeg':ANGLE_EPS,'interiorAngleDefinition':'Angle between two outward physical rays; 180 means straight, 135 means a 45-degree path deflection.','branchPolicy':'A degree>=3 node is not assigned an arbitrary incoming/outgoing route. Its arm angles are reported separately.','overlapPolicy':'Same-direction coincident rays collapse. Native LINE start/end has no electrical travel direction; collinear overlap alone cannot prove physical backtracking.','anchorPolicy':'Same-net pad/via copper envelopes are reported separately; they are not silently counted as acceptable bends.','limits':['FILL/POURED are copper areas, not an ordered trace path; their polygon corners are not track-turn violations.','Copper-only offset contacts have no unique centreline node and require the separate review list.','No native DRC, impedance or manufacturing approval is inferred from an angle pass.']},'summary':summary,'tinySegments':tiny,'unsupported':unsupported,'unanchoredOffsetContacts':unresolved,**result}
 if not report['sourceUnchanged']:report['status']='SOURCE_CHANGED_DURING_READ'
 out=Path(out);out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
 print(json.dumps({'status':report['status'],'summary':summary,'report':str(out.resolve())},ensure_ascii=False,indent=2));return report

def self_test():
 def tracks(points):return[{'id':str(i),'net':'N','layer':1,'a':a,'b':b,'g':LineString([a,b]),'widthMm':.2}for i,(a,b)in enumerate(points)]
 tests=[('right',[((-1,0),(0,0)),((0,0),(0,1))],1,0),('45deg',[((-1,0),(0,0)),((0,0),(1,1))],0,0),('acute',[((-1,0),(0,0)),((0,0),(-.5,1))],1,0),('T',[((-1,0),(1,0)),((0,0),(0,1))],0,1),('X',[((-1,0),(1,0)),((0,-1),(0,1))],0,1),('same_ray_overlap',[((0,0),(2,0)),((0,0),(1,0))],0,0),('overlap_plus_turn',[((0,0),(2,0)),((0,0),(1,0)),((0,0),(0,1))],1,0),('nearly_parallel_acute',[((0,0),(1,0)),((0,0),(1,math.tan(math.radians(.01))))],1,0)]
 for name,lines,nv,nb in tests:
  r=classify(tracks(lines),[]);assert(len(r['violations']),len(r['branches']))==(nv,nb),(name,r)
 pad={'id':'P','ref':'U','pin':'1','net':'N','layer':1,'kind':'pad','g':Point(0,0).buffer(.4)}
 r=classify(tracks(tests[0][1]),[pad]);assert not r['violations']and len(r['embeddedTurns'])==1
 print('PASS: right/45/acute/T/X/same-ray overlap/overlap-turn/nearly-parallel-acute/pad-embedded fixtures')

if __name__=='__main__':
 ap=argparse.ArgumentParser();ap.add_argument('--pcb',type=Path,default=ROOT/'N32H473_KB84_PCB_V1_5/pcb/PCB1.epcb2');ap.add_argument('--out',type=Path,default=HERE/'angle_audit.json');ap.add_argument('--self-test',action='store_true');ap.add_argument('--fail-on-review',action='store_true');args=ap.parse_args()
 if args.self_test:self_test()
 else:
  r=audit(args.pcb,args.out)
  if r['status']=='FAIL_TRUE_TWO_ARM_TURNS'or r['status']=='SOURCE_CHANGED_DURING_READ'or(args.fail_on_review and not r['status'].startswith('PASS')):raise SystemExit(1)

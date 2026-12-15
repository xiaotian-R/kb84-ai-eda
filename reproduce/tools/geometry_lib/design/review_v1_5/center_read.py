import collections, copy, json, math
from pcb_records import main_doc, components, docmap, body_records, transform
from pcb_geometry import primitive_shape,world,path_geom,layer_world
from plan_top_slot_repairs import model,linegeom,endpoints
from shapely.geometry import Point,LineString
from shapely.ops import unary_union
from shapely.strtree import STRtree
from shapely.affinity import translate,rotate
MIL=.0254
CONTACT=1e-7
def require(condition,message):
 if not condition:raise ValueError(message)

def footprint(c,dm):
 attrs={k:r['body']['value']for k,r in c['attrs'].items()};return dm[attrs.get('Footprint')or body_records(dm[attrs['Device']],'META')[-1]['body']['attributes']['Footprint']]

def groups(docs):
 """Exact source SMD centers plus physical groups of touching, equal-net pads."""
 pcb=main_doc(docs);cs=components(pcb);dm=docmap(docs)
 nets={tuple(json.loads(r['head']['id'])[1:]):r['body']['padNet']for r in body_records(pcb,'PAD_NET')};by_component=collections.defaultdict(list)
 for ref,c in cs.items():
  for r in body_records(footprint(c,dm),'PAD'):
   b=r['body'];layer=layer_world(b['layerId'],c);num=str(b.get('num',''))
   hole=b.get('hole') or {}
   if layer not in (1,2)or not num or max(hole.get('width',0),hole.get('height',0))>0:continue
   net=nets.get((c['id'],num,r['head']['id']))
   require(net is not None,'Named SMD pad has no PAD_NET: '+ref+'.'+num)
   shape=world(translate(rotate(primitive_shape(b['defaultPad']),b.get('padAngle',0),origin=(0,0)),b['centerX'],b['centerY']),c)
   x,y=transform(b['centerX'],b['centerY'],c['record']['body'])
   by_component[(ref,layer,net)].append({'ref':ref,'num':num,'id':c['id']+r['head']['id'],'geometry':shape,'center':(x*MIL,-y*MIL)})
 result=[]
 for (ref,layer,net),pads in by_component.items():
  remaining=set(range(len(pads)))
  while remaining:
   ids={remaining.pop()};todo=list(ids)
   while todo:
    a=todo.pop()
    for b in list(remaining):
     if net and pads[a]['geometry'].distance(pads[b]['geometry'])<=CONTACT:
      remaining.remove(b);ids.add(b);todo.append(b)
   selected=[pads[i]for i in sorted(ids)];g=unary_union([p['geometry']for p in selected]);bounds=g.bounds
   center=selected[0]['center']if len(selected)==1 else((bounds[0]+bounds[2])/2,(bounds[1]+bounds[3])/2)
   require(g.buffer(CONTACT).covers(Point(center)),'Merged pad has a non-copper center; manual grouping needed: '+ref)
   result.append({'ref':ref,'numbers':[p['num']for p in selected],'ids':[p['id']for p in selected],'net':net,'layer':layer,'geometry':g,'center':center,'merged':len(selected)>1})
 return sorted(result,key=lambda g:(g['ref'],g['numbers']))

class Geometry:
 def __init__(self,docs):
  self.pcb=main_doc(docs);self.lines={r['head']['id']:copy.deepcopy(r['body'])for r in body_records(self.pcb,'LINE')};self.original=copy.deepcopy(self.lines)
  self.fixed={};self.features={};self.trees={};self.line_trees={};self.dirty={1,2}
  self.line_features={i:self.line_feature(i,b)for i,b in self.lines.items()};self.protected=[];self.tolerance=.003
  for layer in (1,2):
   _,fs=model(docs,layer);self.fixed[layer]=[f for f in fs if f['recordId']not in self.lines]
   for r in body_records(self.pcb,'REGION'):
    b=r['body']
    if b.get('layerId')in (layer,12)and b.get('regionType')=='PROHIBIT'and any(k in b.get('prohibitType',[])for k in ('TRACK','COPPER','FILL')):
     self.fixed[layer].append({'id':r['head']['id'],'recordId':r['head']['id'],'ref':'PCB','kind':'keepout','net':'','geometry':world(path_geom(b['path'])),'clearance':0})
 def line_feature(self,i,b):return {'id':i,'recordId':i,'ref':'PCB','kind':'copper','net':b['netName'],'layer':b['layerId'],'geometry':linegeom(b),'clearance':.1524,'centerline':LineString(endpoints(b))}
 def refresh(self,layer):
  if layer not in self.dirty:return
  lf=[f for f in self.line_features.values()if f['layer']==layer]
  fs=self.fixed[layer]+lf;self.features[layer]=fs;self.trees[layer]=STRtree([f['geometry']for f in fs])
  ids=[i for i,b in self.lines.items()if b['layerId']==layer];self.line_trees[layer]=(ids,STRtree([self.line_features[i]['centerline']for i in ids]));self.dirty.remove(layer)
 def near(self,layer,g,margin=0):
  self.refresh(layer);return[self.features[layer][int(i)]for i in self.trees[layer].query(g.buffer(margin)if margin else g)]
 def center_lines(self,group,tolerance):
  self.refresh(group['layer']);ids,tree=self.line_trees[group['layer']];p=Point(group['center']);out=[]
  for k in tree.query(p.buffer(tolerance)):
   i=ids[int(k)];b=self.lines[i]
   if b['netName']==group['net']and LineString(endpoints(b)).distance(p)<=tolerance:out.append(i)
  return out
 def replace(self,ident,bodies):
  original=self.lines[ident];ids=[]
  signature=hashlib.sha256(json.dumps(bodies,sort_keys=True,separators=(',',':')).encode()).hexdigest()[:16]
  for i,b in enumerate(bodies):
   key=ident if i==0 else uid('kb84-center:'+ident+':'+signature+':'+str(i))
   require(key not in self.lines or key==ident,'Generated center-line ID already exists: '+key)
   self.lines[key]=b;self.line_features[key]=self.line_feature(key,b);ids.append(key)
  self.dirty.add(original['layerId']);return ids

def plain(group):return{k:v for k,v in group.items()if k!='geometry'}

def classify(group,geo,tolerance):
 info=plain(group)
 if not group['net']:return dict(info,state='NO_CONNECT')
 centered=geo.center_lines(group,tolerance)
 if centered:return dict(info,state='MERGED_PAD_CENTERED'if group['merged']else'CENTERED_TRACK',lineIds=centered)
 near=geo.near(group['layer'],group['geometry'],CONTACT);copper=[f for f in near if f['kind']=='copper'and f['net']==group['net']and f['geometry'].distance(group['geometry'])<=CONTACT and f['id']not in group['ids']]
 vias=[f for f in copper if f['recordId']not in geo.lines and f['ref']=='PCB']
 if vias:return dict(info,state='VIA_PAD_CONTACT_ANCHORED',contactIds=[v['id']for v in vias],reason='Existing same-net via/pad copper contact is not moved or given a redundant center stub.')
 terminals=[];through=[];side_contacts=[]
 for f in copper:
  i=f['recordId']
  if i not in geo.lines:continue
  b=geo.lines[i];ep=endpoints(b);inside=[j for j,p in enumerate(ep)if group['geometry'].buffer(CONTACT).covers(Point(p))]
  # A narrow track can contact a large pad only by its round cap while its
  # center endpoint is outside the pad. This is an actual offset terminal,
  # not a centerline passing through the pad, and deserves a real departure.
  eligible=[j for j,p in enumerate(ep)if group['geometry'].distance(Point(p))<=b['width']*MIL/2+CONTACT]
  if not eligible:
   (through if LineString(ep).intersects(group['geometry']) else side_contacts).append(i);continue
  if len(inside)==2:continue  # wholly internal copper is not an external departure
  for j in eligible:
   p=Point(ep[j]);anchors=[a['id']for a in geo.near(group['layer'],p,CONTACT)if a['id']!=i and a['id']not in group['ids']and a['kind']=='copper'and a['net']==b['netName']and a['geometry'].distance(p)<=CONTACT]
   terminals.append({'lineId':i,'end':j,'endpointMm':ep[j],'distanceFromCenterMm':math.dist(ep[j],group['center']),'anchorIds':anchors,'centerEndpointOutsidePad':j not in inside,'capOverlapDepthMm':b['width']*MIL/2-group['geometry'].distance(p)})
 if terminals:return dict(info,state='OFFSET_EDGE_TERMINAL'if all(t['centerEndpointOutsidePad']for t in terminals)else'OFFSET_TERMINAL',terminals=terminals)
 if through:return dict(info,state='OFFSET_THROUGH_TRACK',lineIds=through,reason='Both external endpoints are retained; this tool changes true terminal endpoints only.')
 if side_contacts:return dict(info,state='COPPER_EDGE_SIDE_CONTACT',lineIds=side_contacts,reason='Track copper side touches the pad, but its centerline and both endpoints are outside; manual route review required.')
 return dict(info,state='NO_EDITABLE_TERMINAL',contactIds=[f['id']for f in copper],reason='No isolated external LINE endpoint at this pad; no speculative copper is added.')

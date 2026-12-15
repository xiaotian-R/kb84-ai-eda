import json
import math
from pcb_records import main_doc, components, docmap, body_records
from pcb_geometry import primitive_shape,world,layer_world,path_geom
from shapely.geometry import Point,LineString
from shapely.affinity import rotate,translate
import pad_library as base
MIL=.0254
def endpoints(b):return [(b['startX']*MIL,-b['startY']*MIL),(b['endX']*MIL,-b['endY']*MIL)]

def linegeom(b):return LineString(endpoints(b)).buffer(b['width']*MIL/2,quad_segs=32)

def extract(docs,layer=1):
 pcb=main_doc(docs);cs=components(pcb);dm=docmap(docs);nets={tuple(json.loads(r['head']['id'])[1:]):r['body']['padNet']for r in body_records(pcb,'PAD_NET')};features=[]
 def add(kind,r,c,g,net='',clear=.1524):
  features.append({'id':(c['id'] if c else '')+r['head']['id'],'recordId':r['head']['id'],'ref':c['ref']if c else'PCB','kind':kind,'net':net,'clearance':clear,'geometry':g})
 def consume(r,c=None):
  b=r['body'];t=r['head']['type'];lid=layer_world(b.get('layerId'),c)
  if t=='PAD':
   hb=b.get('hole');has=hb and hb.get('height',0)>0
   net=nets.get((c['id'],str(b.get('num','')),r['head']['id']),'')if c else b.get('netName','')
   g=world(translate(rotate(primitive_shape(b['defaultPad']),b.get('padAngle',0),origin=(0,0)),b['centerX'],b['centerY']),c)
   if lid in (layer,12) and (not has or b.get('plated')):add('copper',r,c,g,net)
   if has and not b.get('plated'):
    g=world(translate(rotate(primitive_shape(hb),b.get('padAngle',0)+b.get('relativeAngle',0),origin=(0,0)),b['centerX'],b['centerY']),c);add('npth',r,c,g,clear=.1524)
  elif t=='VIA':add('copper',r,c,world(Point(b['centerX'],b['centerY']).buffer(b['viaDiameter']/2,quad_segs=64)),b['netName'])
  elif t=='FILL' and lid==12:add('slot',r,c,world(path_geom(b['path']),c),clear=.3)
  elif t in ('LINE','FILL','POLY') and lid==layer:
   g=LineString([(b['startX'],b['startY']),(b['endX'],b['endY'])]).buffer(b['width']/2,quad_segs=64)if t=='LINE'else path_geom(b['path'],t=='FILL',b.get('width',0))
   add('copper',r,c,world(g,c),b.get('netName',''))
 return pcb,features,consume,cs,dm

def model(docs,layer=1):
 pcb,features,consume,cs,dm=extract(docs,layer)
 for c in cs.values():
  for r in base.fp(c,dm)['records']:consume(r,c)
 for r in pcb['records']:consume(r)
 return pcb,features

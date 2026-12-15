"""Hole-preserving installed-client POURED geometry (pro-pcb 4.1.96).

Unlike ordinary PCB coordinates, this installed writer stores POURED paths and
strokeWidth in internal 10-mil units. Native solid manufacturing optimization
also strokes every ring boundary with parent POUR.fineness mil. This module is
read-only and rejects unsupported or ambiguous geometry instead of filling holes.
"""
import math
from shapely.geometry import Point, Polygon, LineString, GeometryCollection
from shapely.affinity import affine_transform
from shapely.ops import unary_union
from shapely.strtree import STRtree

UNIT_MM = .254
CLIENT_SHA256 = '783dae360eb6f656ef26497386d73204a0cf7bdfef12e89e7fb51cc4e57f602c'


def arc_points(start, end, sweep):
    dx, dy = end[0]-start[0], end[1]-start[1]
    chord = math.hypot(dx, dy)
    if chord < 1e-10:
        if abs(sweep) >= 359.999: raise ValueError('Underdetermined full-circle ARC')
        return [start, end]
    if abs(sweep) < 1e-10: return [start, end]
    off = chord/(2*math.tan(math.radians(sweep)/2))
    cx, cy = (start[0]+end[0])/2-dy/chord*off, (start[1]+end[1])/2+dx/chord*off
    radius = math.hypot(start[0]-cx, start[1]-cy)
    start_angle = math.atan2(start[1]-cy, start[0]-cx)
    # <= 1 degree segments and <= 0.2 um chord sag at native scale.
    tolerance = .0002/UNIT_MM
    max_step = min(math.pi/180, 2*math.acos(max(-1,min(1,1-tolerance/radius)))) if radius else math.pi/180
    count = max(8, math.ceil(abs(math.radians(sweep))/max(max_step,1e-7)))
    points = [(cx+radius*math.cos(start_angle+math.radians(sweep)*i/count),cy+radius*math.sin(start_angle+math.radians(sweep)*i/count)) for i in range(count+1)]
    points[0], points[-1] = start, end
    return points


def path_points(path):
    if not path: raise ValueError('Empty poured path')
    if path[0] == 'CIRCLE':
        _,x,y,r = path
        if r<=0: raise ValueError('Nonpositive poured circle')
        # Native og() emits CIRCLE only for a +360-degree sweep.
        count=max(360,math.ceil(2*math.pi/max(1e-7,2*math.acos(max(-1,min(1,1-.0002/UNIT_MM/r))))))
        return [(x+r*math.cos(2*math.pi*i/count),y+r*math.sin(2*math.pi*i/count)) for i in range(count+1)]
    if isinstance(path[0],str): raise ValueError('Unsupported poured path: '+path[0])
    points=[(path[0],path[1])]; i=2; mode='L'
    while i<len(path):
        if isinstance(path[i],str): mode=path[i];i+=1;continue
        if mode=='L':points.append((path[i],path[i+1]));i+=2
        elif mode in ['ARC','CARC']:
            angle,x,y=path[i:i+3];points += arc_points(points[-1],(x,y),angle)[1:];i+=3
        else:raise ValueError('Unsupported poured command '+mode)
    return points


def filled_paths(paths):
    """Preserve holes; accept only rings for which winding/even-odd agree."""
    rings=[]
    for path in paths:
        points=path_points(path)
        # Native ring closure may differ by a few floating-point ulps. Snap
        # only the terminal closure (< 2.54e-10 mm), never repair self-crossing.
        if math.dist(points[0],points[-1])<1e-9:points[-1]=points[0]
        g=Polygon(points)
        if not g.is_valid or g.area<=0:raise ValueError('Non-simple or invalid poured ring')
        area=sum(x1*y2-x2*y1 for (x1,y1),(x2,y2) in zip(points,points[1:]+points[:1]))/2
        if not area:raise ValueError('Zero winding area')
        rings.append((g,1 if area>0 else -1))
    if not rings:return GeometryCollection(),{'rings':0,'holes':0,'islands':0}
    gs=[g for g,s in rings];tree=STRtree(gs);parent=[None]*len(gs)
    for i,g in enumerate(gs):
        containers=[]
        for j0 in tree.query(g):
            j=int(j0)
            if i==j:continue
            h=gs[j]
            if h.covers(g) and h.area>g.area+1e-9:containers.append(j)
            elif g.covers(h) and g.area>h.area+1e-9:continue
            elif g.intersection(h).area>1e-9:raise ValueError('Overlapping or ambiguous poured rings')
        if containers:parent[i]=min(containers,key=lambda j:gs[j].area)
    depth=[]
    for i,(g,sign) in enumerate(rings):
        n=i;chain=[]
        while n is not None:
            if n in chain:raise ValueError('Poured containment cycle')
            chain.append(n);n=parent[n]
        d=len(chain)-1;depth.append(d)
        if (d%2==0)!=(sum(rings[n][1] for n in chain)!=0):raise ValueError('Nonzero and even-odd fill disagree')
    result=[]
    for i,g in enumerate(gs):
        if depth[i]%2:continue
        holes=[list(gs[j].exterior.coords) for j in range(len(gs)) if parent[j]==i]
        q=Polygon(g.exterior.coords,holes)
        if not q.is_valid:raise ValueError('Invalid compound poured polygon')
        result.append(q)
    return unary_union(result),{'rings':len(gs),'holes':sum(d%2 for d in depth),'islands':len(result)}


def polygons(g):
    if g.is_empty:return []
    if g.geom_type=='Polygon':return [g]
    if hasattr(g,'geoms'):return [p for part in g.geoms for p in polygons(part)]
    raise ValueError('Poured output is not area geometry')


def decode_record(record, parent):
    """Return [{geometry in mm Y-down, itemId, islandIndex}], plus evidence stats."""
    pour_type=parent['body'].get('pourType',{})
    if pour_type.get('pourType')!='SOLID':raise ValueError('Only SOLID parent semantics independently established')
    fineness=pour_type.get('fineness',0)
    if not isinstance(fineness,(int,float)) or fineness<0:raise ValueError('Invalid solid fineness')
    items=record['body'].get('pourFill')
    if not isinstance(items,list):raise ValueError('pourFill is not an array')
    output=[];stats={'items':len(items),'filledRings':0,'clearanceHoles':0,'filledIslands':0,'strokeItems':0,'unitMm':UNIT_MM,'solidOptimizationWidthMil':fineness,'maxCurveChordSagMm':.0002}
    for k,item in enumerate(items):
        fill=item.get('fill');width=item.get('strokeWidth');paths=item.get('path')
        if not isinstance(fill,bool) or not isinstance(paths,list) or not isinstance(width,(int,float)) or width<0:raise ValueError('Invalid POURED item')
        if fill and width!=0 or not fill and width<=0:raise ValueError('Noncanonical POURED fill/stroke combination')
        if fill:
            g,st=filled_paths(paths)
            stats['filledRings']+=st['rings'];stats['clearanceHoles']+=st['holes'];stats['filledIslands']+=st['islands']
            # QwA preserves parent SOLID optimization; Fj.buildFillParts strokes
            # every ring by optimizationWidth=fineness/10 in internal units.
            if fineness:g=g.buffer(fineness/10/2,quad_segs=96,join_style=1)
        else:
            # QwA changes solid to a grid-style stroke when strokeWidth != 0.
            g=unary_union([LineString(path_points(p)).buffer(width/2,quad_segs=96,join_style=1) for p in paths])
            stats['strokeItems']+=1
        g=affine_transform(g,[UNIT_MM,0,0,-UNIT_MM,0,0])
        for island,part in enumerate(polygons(g)):
            output.append({'geometry':part,'itemId':item.get('id',str(k)),'islandIndex':island})
    stats['outputPolygons']=len(output);stats['copperAreaMm2']=unary_union([p['geometry'] for p in output]).area
    return output,stats

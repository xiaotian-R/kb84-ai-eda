"""Read-only V1.5 saved-copper acceptance (no native client or repour calls).

python design/review_v1_5/verify_planes.py --pcb PATH --out REPORT.json

Uses the saved native POURED geometry, never its POUR boundary. Every plated
pad/via is an annulus, all physical drills are removed from every copper layer,
and vertical connectivity exists only through a plated barrel. Coordinate
system of all reported geometry: millimetres, top view, X right / Y down.
"""
from __future__ import annotations
import argparse, collections, gzip, hashlib, json, math, sys, time, traceback
from pathlib import Path
from shapely.geometry import Point, Polygon, LineString, GeometryCollection, box, mapping
from shapely.affinity import rotate, scale, translate
from shapely.ops import unary_union
from shapely.strtree import STRtree
from shapely import wkb

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT/'design/pcb_v1'))
from pcb_records import compact, load, main_doc, docmap, components, body_records
from pcb_geometry import world, layer_world
from native_poured_geometry import decode_record, path_points, CLIENT_SHA256
from check_power_integrity import CopperGraph, short_checks, CONTACT, parts

MIL = .0254
LAYERS = [1, 15, 16, 2]
COPPER = {1, 2, *range(15, 47)}
CURVE_SAG = .0002  # native POURED decoder's proven maximum arc sag, mm
MODEL_VERSION = 1


def digest(data): return hashlib.sha256(data).hexdigest()


def dependencies():
    paths = [Path(__file__), ROOT/'design/pcb_v1/pcb_records.py',
             ROOT/'design/pcb_v1/pcb_geometry.py', ROOT/'design/pcb_v1/native_poured_geometry.py',
             ROOT/'design/pcb_v1/check_power_integrity.py']
    return {str(p.resolve()): digest(p.read_bytes()) for p in paths}


def progress(msg): print(msg, flush=True)


def shape_native(s):
    """Exact rectangle or densely sampled round/capsule; unknown shapes fail."""
    typ = s.get('padType', s.get('holeType'))
    w, h = s.get('width', 0), s.get('height', 0)
    if min(w, h) <= 0: raise ValueError('Nonpositive shape size: '+repr(s))
    if typ == 'RECT': return box(-w/2, -h/2, w/2, h/2)
    if typ in ['ELLIPSE', 'ROUND']:
        return scale(Point(0, 0).buffer(1, quad_segs=128), w/2, h/2)
    if typ in ['OVAL', 'SLOT']:
        if w >= h:
            return LineString([(-(w-h)/2, 0), ((w-h)/2, 0)]).buffer(h/2, quad_segs=128)
        return LineString([(0, -(h-w)/2), (0, (h-w)/2)]).buffer(w/2, quad_segs=128)
    raise ValueError('Unsupported copper/drill shape '+repr(s))


def path_native(path, filled=True, width=0):
    if not path: raise ValueError('Empty path')
    if isinstance(path[0], list):
        return unary_union([path_native(p, filled, width) for p in path])
    if path[0] == 'CIRCLE':
        _, x, y, r = path
        if r <= 0: raise ValueError('Nonpositive circle')
        g = Point(x, y).buffer(r, quad_segs=128)
    elif path[0] == 'R':
        _, x, y, w, h, angle, *rest = path
        radius = min(rest[0] if rest else 0, w/2, h/2)
        g = box(x+radius, y-h+radius, x+w-radius, y-radius).buffer(radius, quad_segs=128) if radius else box(x, y-h, x+w, y)
        g = rotate(g, angle, origin=(x+w/2, y-h/2))
    else:
        # path_points native scale is 10x larger than ordinary primitives, so
        # its fixed native error bound is ten times tighter here.
        ps = path_points(path)
        if not filled: return LineString(ps).buffer(width/2, quad_segs=128)
        g = Polygon(ps)
        if not g.is_valid: raise ValueError('Invalid/self-crossing filled path')
    if not g.is_valid or g.is_empty: raise ValueError('Invalid or empty path geometry')
    return g if filled else g.boundary.buffer(width/2, quad_segs=128)


def extract(pcb_path, source_sha):
    ds = compact(load(pcb_path)); pcb = main_doc(ds); dm = docmap(ds); cs = components(pcb)
    physical = [(r['body']['zIndex'], json.loads(r['head']['id'])[1]) for r in body_records(pcb, 'LAYER_PHYS')]
    layer_order = [lid for _, lid in sorted(physical) if lid in COPPER]
    if layer_order != LAYERS: raise ValueError('Unexpected physical copper stack: '+repr(layer_order))
    net_names = sorted(json.loads(r['head']['id'])[1] for r in body_records(pcb, 'NET') if json.loads(r['head']['id'])[1])
    pad_map = {}
    for r in body_records(pcb, 'PAD_NET'):
        key = json.loads(r['head']['id'])
        if len(key) != 4: raise ValueError('PAD_NET has no precise raw-pad identity: '+repr(key))
        k = (key[1], str(key[2]), key[3])
        if k in pad_map: raise ValueError('Duplicate PAD_NET key')
        pad_map[k] = r['body']['padNet']
    features, holes, endpoints, seen_pads, offsets, regions = [], [], [], set(), [], []
    parents = {r['head']['id']: r for r in body_records(pcb, 'POUR')}
    seen_pours, pour_stats = set(), []

    def add(kind, g, r, c=None, layer=None, net='', pad='', **extra):
        if not g.is_valid: raise ValueError('Invalid geometry '+r['head']['id'])
        if g.is_empty: raise ValueError('Empty geometry '+r['head']['id'])
        f = dict(id=f'{c["ref"] if c else "PCB"}/{r["head"]["id"]}/{kind}/{layer}',
                 ref=c['ref'] if c else 'PCB', record_id=r['head']['id'], kind=kind,
                 layer=layer, pad_number=str(pad), net=net, geometry=g, **extra)
        (holes if kind.endswith('_hole') or kind == 'multi_fill_cutout' else features).append(f)
        return f

    def consume(r, c=None):
        b = r['body']; typ = r['head']['type']; rid = r['head']['id']
        lid = layer_world(b.get('layerId'), c)
        if typ == 'PAD':
            num = str(b.get('num', '')); net = b.get('netName', '')
            if c:
                key = (c['id'], num, rid)
                if key in pad_map:
                    net = pad_map[key]; seen_pads.add(key)
                elif num and (lid in COPPER or lid == 12) and (not b.get('hole') or b.get('plated')):
                    raise ValueError('Electrical footprint pad missing PAD_NET '+repr((c['ref'], num, rid)))
                else: net = ''
            if b.get('specialPad'): raise ValueError('Unsupported per-layer special pad '+rid)
            if b.get('unusedInnerLayers'): raise ValueError('Unsupported removed inner pad '+rid)
            a = b.get('padAngle', 0); x, y = b['centerX'], b['centerY']
            pad = translate(rotate(shape_native(b['defaultPad']), a, origin=(0, 0)), x, y)
            hb = b.get('hole'); hole = None; plated = b.get('plated', False)
            if hb and min(hb.get('width', 0), hb.get('height', 0)) > 0:
                # Installed HoleStyle.getShape(): rotate(holeRotation), translate
                # holeOffset, rotate(padRotation), translate(padCenter).
                hx, hy = b.get('padOffsetX', 0), b.get('padOffsetY', 0)
                hole = rotate(shape_native(hb), b.get('relativeAngle', 0), origin=(0, 0))
                hole = translate(rotate(translate(hole, hx, hy), a, origin=(0, 0)), x, y)
                if hx or hy: offsets.append(dict(ref=c['ref'] if c else 'PCB', id=rid, xMil=hx, yMil=hy, padAngle=a, holeRotation=b.get('relativeAngle', 0)))
                add('pth_hole' if plated else 'npth_hole', world(hole, c), r, c, 'THROUGH', net, num)
            if (not hole or plated) and (lid in COPPER or lid == 12):
                lands = LAYERS if lid == 12 else [lid]
                center = list(world(Point(x, y), c).coords)[0]
                g = world(pad.difference(hole) if hole is not None else pad, c)
                for layer in lands: add('pad_copper', g, r, c, layer, net, num, plated=bool(plated and hole is not None), center_mm=center)
                if c and num:
                    endpoints.append(dict(ref=c['ref'], componentId=c['id'], pin=num, rawPadId=rid, net=net, layers=lands, centerMm=center))
        elif typ == 'VIA':
            if b.get('viaType', 'NORMAL') != 'NORMAL' or b.get('unusedInnerLayers'):
                raise ValueError('Only full four-layer through vias supported: '+rid)
            x, y = b['centerX'], b['centerY']; net = b.get('netName', '')
            od, drill = b['viaDiameter'], b['holeDiameter']
            if not od > drill > 0: raise ValueError('Invalid annular via '+rid)
            outer = Point(x, y).buffer(od/2, quad_segs=128)
            h = Point(x, y).buffer(drill/2, quad_segs=128)
            center = list(world(Point(x, y), c).coords)[0]
            add('via_hole', world(h, c), r, c, 'THROUGH', net, center_mm=center)
            for layer in LAYERS:
                add('via_copper', world(outer.difference(h), c), r, c, layer, net,
                    center_mm=center, diameterMm=od*MIL, drillMm=drill*MIL, plated=True)
        elif typ == 'FILL' and lid == 12:
            add('multi_fill_cutout', world(path_native(b['path']), c), r, c, 'THROUGH')
        elif typ in ['LINE', 'FILL', 'POLY'] and lid in COPPER:
            if typ == 'LINE':
                if 'startX' not in b: raise ValueError('Unknown LINE endpoint schema')
                g = LineString([(b['startX'], b['startY']), (b['endX'], b['endY'])]).buffer(b['width']/2, quad_segs=128)
            else: g = path_native(b['path'], filled=typ == 'FILL', width=b.get('width', 0))
            add('track_copper' if typ == 'LINE' else 'fill_copper', world(g, c), r, c, lid, b.get('netName', ''))
        elif typ == 'REGION' and b.get('regionType') == 'PROHIBIT':
            regions.append(dict(id=rid, layer=lid, prohibit=b.get('prohibitType', []), geometry=world(path_native(b['path']), c)))
        elif typ == 'POURED':
            if c: raise ValueError('Component-local computed pour')
            key = json.loads(rid)
            if len(key) != 2 or key[0] != 'POURED' or key[1] not in parents: raise ValueError('Orphan POURED')
            if key[1] in seen_pours: raise ValueError('Duplicate computed pour parent')
            seen_pours.add(key[1]); parent = parents[key[1]]; pb = parent['body']
            progress('Decoding persisted POURED '+pb['netName'])
            gs, stats = decode_record(r, parent)
            pour_stats.append(dict(id=rid, parent=key[1], layer=pb['layerId'], net=pb['netName'], **stats))
            for n, p in enumerate(gs):
                add('poured_copper', p['geometry'], {'head': dict(id=rid+'#'+str(n))}, None,
                    pb['layerId'], pb['netName'], parent_pour=key[1])
        elif typ in ['ARC', 'BEZIER'] and lid in COPPER:
            raise ValueError('Unsupported conductive primitive '+typ)

    for c in cs.values():
        fp = c['attrs'].get('Footprint', {}).get('body', {}).get('value')
        if not fp:
            dev = dm[c['attrs']['Device']['body']['value']]
            fp = body_records(dev, 'META')[-1]['body']['attributes']['Footprint']
        if fp not in dm: raise ValueError('Missing footprint '+c['ref'])
        for r in dm[fp]['records']: consume(r, c)
    for r in pcb['records']: consume(r)
    if set(parents) != seen_pours: raise ValueError('Missing persisted POURED: '+repr(set(parents)-seen_pours))
    # Empty-number mechanical entries are retained in inventory, but do not
    # become fictitious electrical endpoints. All named mappings must resolve.
    unresolved = [list(k)+[v] for k, v in pad_map.items() if k not in seen_pads and v]
    if unresolved: raise ValueError('Unresolved named PAD_NET '+repr(unresolved))
    progress('Subtracting actual drills/cutouts from all four copper layers')
    hg = [f['geometry'] for f in holes]; ht = STRtree(hg); conflicts = []
    for i, h in enumerate(hg):
        for j0 in ht.query(h):
            j = int(j0)
            if j > i and h.intersection(hg[j]).area > 1e-10:
                conflicts.append([holes[i]['id'], holes[j]['id'], h.intersection(hg[j]).area])
    cuts = 0
    for f in features:
        g = f['geometry']; local = [hg[int(j)] for j in ht.query(g) if hg[int(j)].intersects(g)]
        if local:
            f['geometry'] = g.difference(unary_union(local)); cuts += 1
        if not f['geometry'].is_valid: raise ValueError('Invalid drill-subtracted copper '+f['id'])
    meta = dict(sourceSha256=source_sha, components=len(cs), namedNetCount=len(net_names), namedNets=net_names,
                padNetCount=len(pad_map), physicalElectricalPads=len(endpoints), layerOrder=layer_order,
                offsetDrills=offsets, holeCount=len(holes), holeCounts=dict(collections.Counter(h['kind'] for h in holes)),
                drillOverlapIssues=conflicts, copperFeaturesDrillSubtracted=cuts, poured=pour_stats,
                componentRefs=sorted(cs), unresolvedNamedPadNets=unresolved,
                drilledPadTransformEvidence=dict(
                    installedClient='pro-pcb/4.1.96.dea85099/js/pcb.js',
                    installedClientSha256=CLIENT_SHA256,
                    holeStyleGetShape='rotateZ(holeRotation).translate1(holeOffset.x,holeOffset.y,0).rotateZ(padRotation).translate1(padCenter.x,padCenter.y,0)',
                    interpretation='Rotate hole locally; translate holeOffset; rotate pad; translate pad centre; then component bottom mirror/rotation/translation.'))
    return features, holes, endpoints, regions, meta


def geometry(pcb_path, source_sha, cache_dir):
    deps = dependencies(); path = cache_dir/(source_sha+'.json.gz')
    if path.exists():
        with gzip.open(path, 'rt', encoding='utf8') as f: data = json.load(f)
        payload = data['payload']; canonical = json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()
        if data['payloadSha256'] == digest(canonical) and data['dependencies'] == deps and data['sourceSha256'] == source_sha:
            progress('Loading source- and parser-bound geometry cache')
            for key in ['features', 'holes', 'regions']:
                for row in payload[key]: row['geometry'] = wkb.loads(row.pop('wkbHex'), hex=True)
            return payload['features'], payload['holes'], payload['endpoints'], payload['regions'], payload['meta']
    fs, holes, eps, regions, meta = extract(pcb_path, source_sha)
    payload = dict(features=[{**{k:v for k,v in f.items() if k!='geometry'}, 'wkbHex': f['geometry'].wkb_hex} for f in fs],
                   holes=[{**{k:v for k,v in f.items() if k!='geometry'}, 'wkbHex': f['geometry'].wkb_hex} for f in holes],
                   regions=[{**{k:v for k,v in f.items() if k!='geometry'}, 'wkbHex': f['geometry'].wkb_hex} for f in regions],
                   endpoints=eps, meta=meta)
    canonical = json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()
    cache_dir.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, 'wt', encoding='utf8') as f:
        json.dump(dict(sourceSha256=source_sha, dependencies=deps, payloadSha256=digest(canonical), payload=payload), f, separators=(',', ':'))
    return fs, holes, eps, regions, meta


def audit(fs, holes, eps, regions, meta):
    progress('Building four-layer annular-copper/barrel connectivity graph')
    graph = CopperGraph(fs); errors = []; nodes_by_pad = collections.defaultdict(list)
    for i, n in enumerate(graph.nodes):
        if n['kind'] == 'pad_copper': nodes_by_pad[(n['ref'], n['record_id'])].append(i)
    by_net = collections.defaultdict(list); endpoint_status = []
    for ep in eps:
        ids = nodes_by_pad[(ep['ref'], ep['rawPadId'])]; roots = sorted(graph.roots(ids))
        row = {**ep, 'physicalGroups': roots, 'copperNodeCount': len(ids)}; endpoint_status.append(row)
        if ep['net']:
            by_net[ep['net']].append(row)
            if len(roots) != 1: errors.append(dict(type='pad_fragmented_or_empty', endpoint=row))
    net_rows = []
    for net in meta['namedNets']:
        rows = by_net[net]; groups = sorted({g for row in rows for g in row['physicalGroups']})
        copper_groups = sorted({graph.find(i) for i, f in enumerate(graph.nodes) if f['net'] == net})
        ok = bool(rows) and len(groups) == 1 and all(len(row['physicalGroups']) == 1 for row in rows)
        net_rows.append(dict(net=net, endpointCount=len(rows), endpoints=[{k:v for k,v in row.items() if k not in ['layers','centerMm']} for row in rows],
                             endpointGroupCount=len(groups), allCopperGroupCount=len(copper_groups), passed=ok))
        if not ok: errors.append(dict(type='net_endpoints_not_connected', net=net, groups=groups, endpoints=rows))
    unknown = sorted(set(by_net)-set(meta['namedNets']))
    if unknown: errors.append(dict(type='pad_nets_missing_NET_record', nets=unknown))
    if meta['namedNetCount'] != 222: errors.append(dict(type='unexpected_named_net_count', actual=meta['namedNetCount'], expected=222))
    if meta['drillOverlapIssues']: errors.append(dict(type='physical_drills_overlap', items=meta['drillOverlapIssues']))

    def pin(ref, num):
        rows = [e for e in endpoint_status if e['ref'] == ref and e['pin'] == str(num)]
        if not rows: raise ValueError(f'Missing required endpoint {ref}.{num}')
        nets = {r['net'] for r in rows}
        if len(nets) != 1: raise ValueError(f'Conflicting duplicate endpoint net {ref}.{num}')
        return next(iter(nets)), [i for r in rows for i in nodes_by_pad[(ref, r['rawPadId'])]]

    sys_net, _ = pin('U3', 6)
    checks = [('GND', 'GND', 'J1', 'A1'), ('5V_LED', '5V_LED', 'U5', '6'),
              ('+3V3', '+3V3', 'U4', '5'), ('5V_SYS', sys_net, 'U3', '6'), ('VBUS_RAW', 'VBUS_RAW', 'U3', '1')]
    power = []
    for name, net, ref, number in checks:
        actual, ids = pin(ref, number)
        row = next((r for r in net_rows if r['net'] == net), None)
        ok = actual == net and row is not None and row['passed']
        power.append(dict(logicalName=name, nativeNet=net, anchor=f'{ref}.{number}', endpointCount=row['endpointCount'] if row else 0,
                          allCopperGroupCount=row['allCopperGroupCount'] if row else 0, passed=ok))
        if not ok: errors.append(dict(type='power_net_failed', logicalName=name, nativeNet=net))
    # All three system-power devices must share the same copper, not merely
    # three independently routed nets inferred from names.
    if pin('U4', 1)[0] != sys_net or pin('U5', 1)[0] != sys_net:
        errors.append(dict(type='system_power_pin_net_mismatch'))
    plane_rows = []
    for net, layer in [('GND', 15), ('5V_LED', 16)]:
        ids = graph.plane_nodes(net, layer); roots = graph.roots(ids)
        rows = by_net[net]; all_connected = bool(ids) and all(set(e['physicalGroups']) & roots for e in rows)
        plane_rows.append(dict(net=net, layer=layer, physicalSavedPolygons=len(ids), copperGroupCount=len(roots), allEndpointsConnected=all_connected))
        if not all_connected: errors.append(dict(type='endpoints_not_connected_to_saved_plane', net=net, layer=layer))
    led_rows = []
    for n in range(1, 85):
        row = dict(led='LED'+str(n), localCap='C'+str(300+n), passed=True, terminals=[])
        for ref in [row['led'], row['localCap']]:
            for net, layer in [('GND', 15), ('5V_LED', 16)]:
                found = [e for e in endpoint_status if e['ref'] == ref and e['net'] == net]
                roots = graph.roots(graph.plane_nodes(net, layer))
                ok = bool(found) and all(set(e['physicalGroups']) & roots for e in found)
                row['terminals'].append(dict(ref=ref, net=net, pins=[e['pin'] for e in found], connectedToPlane=ok))
                row['passed'] &= ok
        led_rows.append(row)
        if not row['passed']: errors.append(dict(type='LED_local_bypass_not_connected', data=row))

    epnet, epids = pin('U1', 49)
    ep = unary_union([graph.nodes[i]['geometry'] for i in epids])
    # Drill-subtracted EP is deliberately perforated. Test the original pad's
    # exterior silhouette, then require every via annulus to touch EP copper.
    ep_outline = unary_union([Polygon(p.exterior) for p in parts(ep)])
    ep_vias = {}
    for i, f in enumerate(graph.nodes):
        if f['kind'] == 'via_copper' and f['layer'] == 1 and ep_outline.covers(Point(f['center_mm'])):
            ep_vias[f['record_id']] = (i, f)
    ep_rows = []
    plane_ids = graph.plane_nodes('GND', 15)
    for rid, (i, f) in ep_vias.items():
        l2 = [j for j,n in enumerate(graph.nodes) if n['record_id']==rid and n['kind']=='via_copper' and n['layer']==15]
        direct_ep = any(f['geometry'].distance(graph.nodes[j]['geometry']) <= CONTACT for j in epids)
        direct_l2 = bool(l2) and any(graph.nodes[j]['geometry'].distance(graph.nodes[k]['geometry']) <= CONTACT for j in l2 for k in plane_ids)
        ok = f['net'] == 'GND' and direct_ep and direct_l2 and graph.connected([i], epids)
        ep_rows.append(dict(id=rid, centerMm=f['center_mm'], diameterMm=f['diameterMm'], drillMm=f['drillMm'],
                            directTopEPContact=direct_ep, directL2PlaneContact=direct_l2, passed=ok))
    ep_ok = epnet == 'GND' and len(ep_rows) == 9 and all(r['passed'] for r in ep_rows)
    if not ep_ok: errors.append(dict(type='EP_nine_barrel_contact_failed', actualCount=len(ep_rows)))

    # Exact saved footprint land envelope, not approximate nominal case size.
    x1 = [f['geometry'] for f in fs if f['ref']=='X1' and f['kind']=='pad_copper']
    envelope = box(*unary_union(x1).bounds)
    hse = {pin('X1', 1)[0], pin('X1', 3)[0], pin('U1', 5)[0], pin('U1', 6)[0]}
    x1_issues = []
    if not hse or '' in hse or 'GND' in hse: x1_issues.append(dict(type='unexpected_HSE_nets', nets=sorted(hse)))
    if pin('X1', 2)[0]!='GND' or pin('X1', 4)[0]!='GND': x1_issues.append(dict(type='crystal_case_not_GND'))
    for f in fs:
        if f['net']=='GND' or (f['layer']==1 and f['net'] in hse): continue
        overlap = f['geometry'].intersection(envelope)
        if not overlap.is_empty and overlap.area > 1e-10:
            x1_issues.append(dict(type='unrelated_copper_in_X1_envelope', id=f['id'], net=f['net'], layer=f['layer'], areaMm2=overlap.area))
    # HSE nets must stay entirely on Top, including vias outside the envelope.
    off_top = [f['id'] for f in fs if f['net'] in hse and f['layer'] != 1 and not f['geometry'].is_empty]
    if off_top: x1_issues.append(dict(type='HSE_copper_not_Top_only', ids=off_top))
    saved_l2 = unary_union([f['geometry'] for f in fs if f['kind']=='poured_copper' and f['net']=='GND' and f['layer']==15])
    drill_union = unary_union([h['geometry'] for h in holes if h['geometry'].intersects(envelope)])
    reference_area = envelope.difference(drill_union)
    missing = reference_area.difference(saved_l2)
    # Report raw missing area; only tessellation-sized strips next to actual
    # saved copper/hole boundaries may be numerical. No bulk area waiver.
    missing_resolved = reference_area.difference(saved_l2.buffer(CURVE_SAG+1e-8))
    if not missing_resolved.is_empty and missing_resolved.area > 1e-10:
        nearby = []
        for f in fs:
            if f['layer']==15 and f['kind'] in ['via_copper','pad_copper'] and f['net']!='GND':
                distance=f['geometry'].distance(missing_resolved)
                if distance < .6:
                    nearby.append(dict(id=f['id'], net=f['net'], centerMm=f.get('center_mm'), distanceToGapMm=distance))
        x1_issues.append(dict(type='X1_L2_GND_reference_gap', areaMm2=missing_resolved.area,
                              boundsMm=list(missing_resolved.bounds), nearbyForeignL2Lands=sorted(nearby,key=lambda f:f['distanceToGapMm']),
                              geometryMm=mapping(missing_resolved)))
    saved_l3 = unary_union([f['geometry'] for f in fs if f['kind']=='poured_copper' and f['layer']==16])
    l3_overlap = saved_l3.intersection(envelope)
    if l3_overlap.area > 1e-10: x1_issues.append(dict(type='X1_L3_actual_pour_present', areaMm2=l3_overlap.area))
    keepouts = [r for r in regions if r['layer']==16 and {'TRACK','COPPER','PLANE'} <= set(r['prohibit']) and r['geometry'].buffer(1e-7).covers(envelope)]
    if not keepouts: x1_issues.append(dict(type='X1_L3_keepout_missing_or_incomplete'))
    crystal = dict(passed=not x1_issues, envelopeBoundsMm=list(envelope.bounds), topHseNets=sorted(hse),
                   l2ReferenceTargetAreaMm2=reference_area.area, l2RawMissingAreaMm2=missing.area,
                   l2MissingBeyondDocumentedCurveSagMm2=missing_resolved.area, curveSagAllowanceMm=CURVE_SAG,
                   l3SavedPourOverlapMm2=l3_overlap.area, l3Keepouts=[r['id'] for r in keepouts], issues=x1_issues)
    errors += x1_issues
    progress('Checking different-net physical contact')
    shorts = short_checks(graph, set(meta['namedNets']))
    errors += [dict(type='different_net_copper_contact', **s) for s in shorts]
    return dict(status='PASS' if not errors else 'FAIL', passed=not errors, errorCount=len(errors), errors=errors,
                graph=dict(copperNodes=len(graph.nodes), contactToleranceMm=CONTACT, drillCoreConductive=False,
                           verticalConnection='Only plated via/pad record barrels; no coordinate-only joining'),
                allNamedNetworks=dict(expected=222, actual=len(net_rows), passed=sum(r['passed'] for r in net_rows), rows=net_rows),
                powerNetworks=power, actualPlanes=plane_rows, ledAndLocalBypass=dict(expectedPairs=84, passedPairs=sum(r['passed'] for r in led_rows), rows=led_rows),
                mcuExposedPad=dict(passed=ep_ok, net=epnet, expectedViaCount=9, actualViaCount=len(ep_rows), vias=ep_rows),
                crystal=crystal, differentNetContacts=shorts)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pcb', type=Path, default=ROOT/'N32H473_KB84_PCB_V1_5/pcb/PCB1.epcb2')
    p.add_argument('--out', type=Path, default=HERE/'plane_validation.json')
    p.add_argument('--cache-dir', type=Path, default=HERE/'plane_geometry_cache')
    a=p.parse_args(); start=time.time(); source_sha=digest(a.pcb.read_bytes())
    report=dict(source=str(a.pcb.resolve()), sourceSha256=source_sha, parserDependencies=dependencies(),
                coordinateSystem='mm, top view X-right/Y-down',
                limitations=['Saved POURED is audited as persisted; caller must bind this report to a successful native repour/cold-open report for the same source SHA.',
                             'This is copper connectivity and local reference-plane verification, not a power-current, thermal, oscillator-startup, impedance or manufacturing qualification.',
                             'Native POURED arc chord sag <=0.0002 mm; ordinary pad/drill round shapes use 128 segments per quadrant.',
                             'Every physical pad instance is checked; duplicate pad numbers are not collapsed. Disconnected unused copper islands are counted separately from endpoint connectivity.'])
    try:
        fs, holes, eps, regions, meta=geometry(a.pcb, source_sha, a.cache_dir)
        report['extraction']=meta
        report.update(audit(fs, holes, eps, regions, meta))
    except Exception as ex:
        report.update(status='ERROR', passed=False, error=str(ex), traceback=traceback.format_exc())
    report['sourceUnchanged']=digest(a.pcb.read_bytes())==source_sha
    if not report['sourceUnchanged']: report.update(status='SOURCE_CHANGED_RETRY', passed=False)
    report['elapsedSeconds']=round(time.time()-start, 3)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
    print(json.dumps({k:report[k] for k in ['status','passed','sourceSha256','sourceUnchanged','elapsedSeconds']}, ensure_ascii=False))
    print(str(a.out.resolve()))
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__': main()

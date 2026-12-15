"""Read final persisted EasyEDA PCB copper and audit KB84 V1.5 layout invariants."""
import argparse
import collections
import hashlib
import json
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parent / 'geometry_lib' / 'design'
sys.path[:0] = [str(LIB/'review_v1_5'), str(LIB/'pcb_v1')]
from pcb_records import load, compact
import angle_audit
import center_read
import mount_read
import socket_read
import verify_planes


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf8')


def run(pcb, out):
    if out.exists() and any(out.iterdir()):
        raise ValueError('Use a new or empty output directory.')
    if not pcb.is_file() or pcb.suffix.lower() != '.epcb2':
        raise ValueError('Supply an existing .epcb2 file saved by the native editor.')
    out.mkdir(parents=True, exist_ok=True)
    sha = hashlib.sha256(pcb.read_bytes()).hexdigest()
    native = compact(load(pcb))
    angle = angle_audit.audit(pcb,out/'angles.json')
    s = angle['summary']
    geometries = center_read.Geometry(native)
    centers = [center_read.classify(g,geometries,.003) for g in center_read.groups(native)]
    counts = collections.Counter(r['state'] for r in centers)
    direct = sorted((r['ref'],','.join(r['numbers'])) for r in centers if r['state']=='VIA_PAD_CONTACT_ANCHORED')
    allowed = {('SW42','1'),('U1','49'),('U3','2'),('U5','2')}
    ordinary = [r for r in centers if r['state'] not in {'CENTERED_TRACK','MERGED_PAD_CENTERED','NO_CONNECT','VIA_PAD_CONTACT_ANCHORED'}]
    write(out/'centers.json',{'counts':counts,'directContacts':direct,'review':ordinary})
    passives=mount_read.crossings(pcb)
    other=socket_read.run(pcb)
    write(out/'passive-crossings.json',passives)
    write(out/'other-two-pad.json',other)
    features, holes, endpoints, regions, meta = verify_planes.geometry(pcb,sha,out/'cache')
    planes=verify_planes.audit(features,holes,endpoints,regions,meta)
    write(out/'saved-copper.json',planes)
    summary={'pcbSha256':sha,'tracks':s['tracks'],'bendViolations':s['trueTwoArmViolations'],
             'below135WithinTolerance':s['unanchoredObtuseBendsBelow135'],'unresolvedContacts':s['unanchoredOffsetContactsRequiringReview'],
             'centerCounts':counts,'directContacts':direct,'ordinaryOffCenter':len(ordinary),'passiveCrossings':len(passives),
             'socketAndButtonCrossings':other['trackEntries'],'socketAndButtonsInspected':other['instancesScanned'],
             'connectedNamedNets':planes['allNamedNetworks']['passed'],'ledAndDecouplingPairs':planes['ledAndLocalBypass']['passedPairs'],
             'exposedPadVias':planes['mcuExposedPad']['actualViaCount'],'planesPassed':planes['passed'],
             'crystal':planes['crystal'],'sourceUnchanged':hashlib.sha256(pcb.read_bytes()).hexdigest()==sha}
    summary['pass']=all([angle['status'].startswith('PASS'),not s['unsupported'],not s['unanchoredObtuseBendsBelow135'],
                         not s['unanchoredOffsetContactsRequiringReview'],not ordinary,set(direct)<=allowed,
                         not passives,other['status']=='PASS',other['instancesScanned']==86,planes['passed'],
                         summary['sourceUnchanged']])
    write(out/'summary.json',summary)
    print(json.dumps({k:v for k,v in summary.items() if k!='crystal'},ensure_ascii=False))
    return 0 if summary['pass'] else 1


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pcb',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    sys.exit(run(args.pcb.resolve(),args.out.resolve()))

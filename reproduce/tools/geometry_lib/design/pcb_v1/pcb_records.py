"""Small lossless reader/writer for native eprj3 record containers.

Keeps document headers and library records. Compact() resolves append-only
updates by ticket within the same document, including tombstones.
"""
from __future__ import annotations
import json, pathlib, hashlib, copy, math

MIL = 0.0254
HERE = pathlib.Path(__file__).resolve().parent
BASE = HERE.parent.parent
PROJECT = BASE / 'N32H473_KB84_PCB_V1'

def load(path):
    docs=[]; doc=None
    for line in pathlib.Path(path).read_text(encoding='utf-8-sig').splitlines():
        if not line.strip(): continue
        h, b = line.split('||',1)
        h=json.loads(h); b=b[:-1] if b.endswith('|') else b
        b=json.loads(b) if b else None
        if h['type']=='DOCHEAD':
            doc={'head':h,'body':b,'records':[]}; docs.append(doc)
        else: doc['records'].append({'head':h,'body':b})
    return docs

def compact(docs):
    out=[]
    for doc in docs:
        records={}
        for r in doc['records']:
            key=r['head'].get('id')
            if key not in records or r['head'].get('ticket',0)>=records[key]['head'].get('ticket',0): records[key]=r
        d=copy.deepcopy(doc); d['records']=[r for r in records.values() if r['body'] is not None]; out.append(d)
    return out

def save(path,docs):
    lines=[]
    def emit(h,b): lines.append(json.dumps(h,separators=(',',':'),ensure_ascii=False)+'||'+(json.dumps(b,separators=(',',':'),ensure_ascii=False) if b is not None else '')+'|')
    for doc in docs:
        emit(doc['head'],doc['body'])
        for r in doc['records']: emit(r['head'],r['body'])
    pathlib.Path(path).write_text('\n'.join(lines)+'\n',encoding='utf-8')

def uid(value): return hashlib.sha256(value.encode()).hexdigest()[:16]
def rec(typ,body,key): return {'head':{'type':typ,'id':key,'ticket':1},'body':body}
def body_records(doc,typ): return [r for r in doc['records'] if r['head']['type']==typ]
def docmap(docs): return {d['body']['uuid']:d for d in docs}
def main_doc(docs): return next(d for d in docs if d['body']['docType']=='PCB')
def mm(v): return round(v/MIL,6)
def xy(x,y): return mm(x),-mm(y)
def transform(x,y,c):
    a=math.radians(c['angle']); co=math.cos(a); si=math.sin(a)
    if c['layerId']==2: y=-y
    return c['x']+x*co-y*si,c['y']+x*si+y*co

def components(doc):
    cs={r['head']['id']:{'record':r,'attrs':{}} for r in body_records(doc,'COMPONENT')}
    for r in body_records(doc,'ATTR'):
        b=r['body']
        if b['parentId'] in cs: cs[b['parentId']]['attrs'][b['key']]=r
    for cid,c in cs.items():
        c['id']=cid
        c['ref']=c['attrs']['Designator']['body']['value']
    return {c['ref']:c for c in cs.values()}

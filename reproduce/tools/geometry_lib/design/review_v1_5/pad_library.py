from pcb_records import body_records
def effective(c,dm):
    attrs={k:r['body']['value'] for k,r in c['attrs'].items()}
    base=dict(body_records(dm[attrs['Device']],'META')[-1]['body']['attributes']);base.update(attrs)
    return base

def fp(c,dm):return dm[effective(c,dm)['Footprint']]

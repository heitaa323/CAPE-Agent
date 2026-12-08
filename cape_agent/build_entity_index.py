"""Build unique spelling aliases from the frozen SIPRI snapshot, not test answers."""
import csv
import hashlib
import json
from pathlib import Path
import sys
from .entity_grounding import spelling_key

EXPECTED='1088d3058e7e40ede896f8376ce871a63323a6744caa596d58abd39a273a2301'

def build(path):
    assert hashlib.sha256(path.read_bytes()).hexdigest()==EXPECTED,'UNEXPECTED_SIPRI_SNAPSHOT'
    groups={field:{} for field in ('designation','recipient','supplier')}
    with path.open(encoding='utf-8-sig',newline='') as stream:
        for _ in range(11): next(stream)
        rows=0
        for row in csv.DictReader(stream):
            rows+=1
            for field,column in (('designation','Designation'),('recipient','Recipient'),('supplier','Supplier')):
                label=row[column].strip()
                if label:groups[field].setdefault(spelling_key(field,label),set()).add(label)
    assert rows==56842,('UNEXPECTED_ROW_COUNT',rows)
    return {'snapshot_sha256':EXPECTED,'rows':rows,'policy':'exact question anchor + unique snapshot label; W only',
            'labels':{field:{key:sorted(labels) for key,labels in values.items()} for field,values in groups.items()}}

if __name__=='__main__':
    result=build(Path(sys.argv[1]))
    with Path(__file__).with_name('entity_index.json').open('x',encoding='utf-8') as stream:
        json.dump(result,stream,ensure_ascii=False,indent=2)
    print(json.dumps({field:len(items) for field,items in result['labels'].items()}))

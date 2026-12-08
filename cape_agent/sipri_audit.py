"""Independent CSV certification for SIPRI lookup/earliest YEAR outputs only."""
import csv
import hashlib
from pathlib import Path
import re

def norm(x): return ' '.join(str(x).casefold().split())

def file_hash(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()

def certify(records,path,evidence_digest):
    if not records: return {}
    digest=file_hash(path)
    with Path(path).open(encoding='utf-8-sig',newline='') as f:
        for _ in range(11): next(f)
        rows=list(csv.DictReader(f))
    results={}
    for rec in records:
        if rec.get('source')!='SIPRI' or rec.get('measure')!='DELIVERY_YEAR' or rec.get('unit')!='calendar_year': raise ValueError('SIPRI_UNSUPPORTED_CONTRACT')
        if rec.get('snapshot_sha256',{}).get('sipri')!=digest: raise ValueError('SIPRI_SNAPSHOT_MISMATCH')
        fields=rec.get('resolved_inputs',{});action=rec.get('action')
        if action=='sipri.first_delivery_after':
            if set(fields)!={'recipient','designation','delivery_year'} or rec.get('statistic')!='ARGMIN_YEAR' or rec.get('output_field')!='first_delivery_year' or rec.get('operation')!='ARGMIN_FILTER_PROJECT': raise ValueError('SIPRI_EARLIEST_CONTRACT')
            bound=fields['delivery_year']
            if not isinstance(bound,dict) or set(bound)!={'operator','value'} or bound['operator']!='gt' or type(bound['value']) is not int: raise ValueError('SIPRI_BOUND')
        elif action=='sipri.lookup_delivery_year':
            if set(fields)!={'recipient','supplier','designation'} or rec.get('statistic')!='SINGLE_RECORD' or rec.get('output_field')!='delivery_year' or rec.get('operation')!='FILTER_PROJECT': raise ValueError('SIPRI_LOOKUP_CONTRACT')
        else: raise ValueError('SIPRI_UNSUPPORTED_ACTION')
        selected=[]
        for idx,row in enumerate(rows):
            if norm(row['Recipient'])!=norm(fields['recipient']) or norm(row['Designation'])!=norm(fields['designation']): continue
            if action=='sipri.lookup_delivery_year' and norm(row['Supplier'])!=norm(fields['supplier']): continue
            raw=row.get('Delivery year','').strip()
            if not re.fullmatch(r'\d{4}',raw): raise ValueError('SIPRI_YEAR_NOT_EXACT_INTEGER')
            year=int(raw)
            if action=='sipri.first_delivery_after' and year<=fields['delivery_year']['value']: continue
            selected.append((idx,row,year))
        if not selected: raise ValueError('SIPRI_EMPTY_CERTIFICATION')
        if action=='sipri.first_delivery_after':
            year=min(x[2] for x in selected); selected=[x for x in selected if x[2]==year]
            suppliers={x[1]['Supplier'].strip() for x in selected}
            if len(suppliers)!=1: raise ValueError('SIPRI_SUPPLIER_NOT_UNIQUE')
        else:
            if len(selected)!=1: raise ValueError('SIPRI_LOOKUP_NOT_UNIQUE')
            year=selected[0][2]
        expected_locators=[x[0] for x in selected]
        expected_ids=[str(x[1]['SIPRI AT Database ID']) for x in selected]
        locators=rec.get('record_locators')
        if not isinstance(locators,list) or len(locators)!=len(expected_locators) or set(map(str,locators))!=set(map(str,expected_locators)): raise ValueError('SIPRI_LOCATOR_POPULATION_MISMATCH')
        if sorted(map(str,rec.get('record_ids',[])))!=sorted(expected_ids): raise ValueError('SIPRI_RECORD_ID_MISMATCH')
        if rec.get('cardinality_observed')!=len(selected) or type(rec.get('value')) is not int or rec['value']!=year: raise ValueError('SIPRI_VALUE_OR_COUNT_MISMATCH')
        key=(rec['step_id'],rec['output_field'])
        if key in results: raise ValueError('SIPRI_DUPLICATE_EVIDENCE')
        results[key]={'state':'VERIFIED_SNAPSHOT_INTEGER','evidence_id':rec['id'],'evidence_sha256':evidence_digest(rec),
                      'value':year,'snapshot_sha256':rec['snapshot_sha256'],'row_count':len(selected),'proof_scope':'CSV_SNAPSHOT_ONLY','raw_field':'Delivery year'}
    return results

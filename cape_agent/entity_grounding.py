"""Narrow question-grounded spelling resolution; no fuzzy matching or plan input."""
import copy
from functools import lru_cache
import json
from pathlib import Path
import re
import unicodedata

EXPECTED='1088d3058e7e40ede896f8376ce871a63323a6744caa596d58abd39a273a2301'

def spelling_key(field,value):
    value=' '.join(value.split()).casefold()
    if field=='designation':return re.sub(r'[\s-]+$','',value)
    return ''.join(c for c in unicodedata.normalize('NFKD',value) if not unicodedata.combining(c))

@lru_cache(maxsize=1)
def load_index():
    path=Path(__file__).with_name('entity_index.json')
    if not path.exists():return None
    obj=json.loads(path.read_text(encoding='utf-8'))
    if obj.get('snapshot_sha256')!=EXPECTED:raise ValueError('ENTITY_INDEX_SNAPSHOT_MISMATCH')
    return obj['labels']

def anchored(question,label):
    # Whole literal label in the question, not a substring of a longer model.
    pattern=r'(?<![\w-])'+re.escape(label)+r'(?![\w-])'
    return re.search(pattern,question,re.IGNORECASE) is not None

def resolve(field,value,question,index):
    if not isinstance(value,str) or not index:return value
    labels=index.get(field,{}).get(spelling_key(field,value),[])
    if len(labels)!=1:return value
    label=labels[0]
    if label==value or not anchored(question,label):return value
    return label

def canonicalize(obj,question,index=None):
    result=copy.deepcopy(obj);audit=[]
    index=load_index() if index is None else index
    for req in result['requirements']:
        if req['source']!='SIPRI':continue
        fields=[('object','recipient',req)]
        fields.extend((name,name,req['filters']) for name in ('designation','supplier') if name in req['filters'])
        for name,kind,holder in fields:
            old=holder[name];new=resolve(kind,old,question,index)
            if old!=new:
                holder[name]=new
                audit.append({'requirement':req['id'],'field':name,'input':old,'canonical':new,
                              'basis':'unique spelling class in frozen SIPRI snapshot AND exact original-question anchor',
                              'snapshot_sha256':EXPECTED})
    return result,audit


def canonicalize_plan(plan,question,index=None):
    """Apply the SAME anchored spelling policy to a copy of SIPRI inputs.

    Does not use W, answers or query success; never adds missing constraints.
    The normalized copy must be used both for verification and execution.
    """
    result=copy.deepcopy(plan);audit=[]
    if not isinstance(result,dict) or not isinstance(result.get('steps'),list):return result,audit
    index=load_index() if index is None else index
    for step in result['steps']:
        if not isinstance(step,dict) or step.get('action') not in (
                'sipri.lookup_delivery_year','sipri.first_delivery_after','sipri.sum_delivered'):continue
        args=step.get('arguments')
        if not isinstance(args,dict):continue
        for field in ('recipient','supplier','designation'):
            if field not in args or not isinstance(args[field],str):continue
            old=args[field];new=resolve(field,old,question,index)
            if old!=new:
                args[field]=new
                audit.append({'step_id':step.get('id'),'field':field,'input':old,'canonical':new,
                              'basis':'unique spelling class in frozen SIPRI snapshot AND exact original-question anchor',
                              'snapshot_sha256':EXPECTED})
    return result,audit

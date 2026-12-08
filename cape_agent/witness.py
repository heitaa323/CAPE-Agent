"""Instance-level extension of R77-W: one question-only model witness.

No general intent tree or third model review. Completeness still depends on
the model and must be measured separately from deterministic matching.
"""
import json
import copy
import re
import hashlib
from . import entity_grounding

# signature -> action, output, semantic measure, statistic, unit, object param
MAP={
 ('SIPRI','LOOKUP','YEAR'):('sipri.lookup_delivery_year','delivery_year','DELIVERY_YEAR','SINGLE_RECORD','calendar_year','recipient'),
 ('SIPRI','EARLIEST_AFTER','YEAR'):('sipri.first_delivery_after','first_delivery_year','DELIVERY_YEAR','ARGMIN_YEAR','calendar_year','recipient'),
 ('SIPRI','EARLIEST_AFTER','SUPPLIER'):('sipri.first_delivery_after','unique_supplier','SUPPLIER','ARGMIN_YEAR_UNIQUE_SUPPLIER','entity','recipient'),
 ('SIPRI','SUM','DELIVERED_UNITS'):('sipri.sum_delivered','delivered_quantity','DELIVERED_QUANTITY','SUM_NUMBERS_DELIVERED','delivered_units','recipient'),
 ('UCDP','SUM','FATALITIES'):('ucdp.sum_fatalities','fatality_total','FATALITIES','SUM_BEST','persons','country'),
 ('UCDP','UNIQUE_VALUE','SIDE_B'):('ucdp.unique_side_b','unique_side_b','SIDE_B','UNIQUE_NON_GENERIC','entity','country'),
}
HEAD='''Extract requested operation obligations independently from QUESTION. Do not solve, make a tool plan, or provide factual values. Preserve requirements that the tools cannot satisfy. The final arithmetic may be exactly one signed subtraction or division of two query outputs; anything beyond that must be identified in unsupported. Tool existence is not a reason to simplify the request.
Return JSON with exactly status, requirements, calculation, answer, unsupported, unknowns.
Example shape (replace ALL placeholders from QUESTION):
{"status":"COMPLETE","requirements":[{"id":"r1","source":"UCDP","operation":"SUM","measure":"FATALITIES","object":"Country","filters":{"year":1901}},{"id":"r2","source":"UCDP","operation":"SUM","measure":"FATALITIES","object":"Country","filters":{"year":1902}}],"calculation":{"operation":"SUBTRACT","left":"r2","right":"r1"},"answer":{"parts":[{"calculation":true}]},"unsupported":[],"unknowns":[]}.
Use status COMPLETE only if all requested operations and final output are represented; otherwise UNSURE with unknowns. Each requirement is one required data result, including intermediate results needed as query parameters. Distinct countries/years need distinct requirements, even for the same operation. Identical queries may share a requirement. A requirement is NOT a plan step; never include step IDs or computed values.
Supported query signatures: SIPRI LOOKUP YEAR; SIPRI EARLIEST_AFTER YEAR; SIPRI EARLIEST_AFTER SUPPLIER; SIPRI SUM DELIVERED_UNITS; UCDP SUM FATALITIES; UCDP UNIQUE_VALUE SIDE_B.
measure must use these semantic enums, not a tool output field name: YEAR, SUPPLIER, DELIVERED_UNITS, FATALITIES, SIDE_B. In particular first_delivery_year is an output field; its measure is YEAR.
object is the requested recipient/country. filters use original tool parameter names except recipient/country: LOOKUP needs supplier and designation; EARLIEST_AFTER needs designation and year_gt; SIPRI SUM needs designation and optional delivery_year; UCDP needs year. For a year supplied by another requested result use {"requirement":"r1"}, never a guessed literal year. For an earliest-delivery query needed to supply that year include a YEAR requirement. To report its supplier as well, include a separate SUPPLIER requirement with the same query constraints; both can match one tool call.
For unsupported COUNT/MEAN/MEDIAN/financial/other requests record exact relevant QUESTION substrings in unsupported; do not substitute SUM or UNIQUE_VALUE. An absolute difference needs ABS, a percentage transformation needs additional arithmetic/formatting, and rounding needs a precision policy: these are unsupported in this version and must not disappear. A negated instruction not to take ABS does not request ABS. If order/year/entity is genuinely unspecified, use UNSURE and unknowns; do not guess. Difference-between without signed order or explicit absolute meaning is ambiguous.
For subtraction of A FROM B use left=B,right=A. How many fewer in A than B means B-A. Division A by B means left=A,right=B, including passive divided by. calculation is null when no arithmetic is requested. Do not include CONCAT as a data requirement: answer.parts specifies only the exact ordered factual answer components, each as {"requirement":"r1"}; arithmetic answer is [{"calculation":true}]. Omit separator strings: the program reads explicit rendering instructions from QUESTION separately. Do not omit or reorder factual components. No arbitrary literal factual answers. Requirements not reported can still supply query dependencies. Separate actual output order from chronological order.
Do not repeat QUESTION or include quote fields in requirements: the program binds this extraction to its input once. That binding is not proof of correct understanding. unsupported items remain verbatim QUESTION substrings. Unknown database contents are not semantic ambiguity. Return only JSON.
'''

def prompt(question,reg):
    public={k:{p:v[p] for p in ('semantics','params','outputs')} for k,v in reg['actions'].items()}
    return HEAD+'\nPUBLIC TOOL CONTRACTS:\n'+json.dumps(public,ensure_ascii=False)+'\nQUESTION:\n'+question

def output_schema(question):
    """Typed generation like original R77-W; no labels or correct semantics."""
    def obj(properties):return {'type':'object','additionalProperties':False,'required':list(properties),'properties':properties}
    string={'type':'string'}
    ref=obj({'requirement':{'type':'string','minLength':1}})
    filters={'type':'object','additionalProperties':False,'properties':{
        'year':{'anyOf':[{'type':'integer'},ref]},'year_gt':{'type':'integer'},
        'supplier':string,'designation':string,'delivery_year':{'type':'integer'}}}
    requirement=obj({'id':{'type':'string','minLength':1},
        'source':{'type':'string','enum':['SIPRI','UCDP','OTHER']},
        'operation':{'type':'string','enum':['LOOKUP','EARLIEST_AFTER','SUM','UNIQUE_VALUE','COUNT','MEAN','MEDIAN','MIN','MAX','SORT','OTHER']},
        'measure':{'type':'string','enum':['YEAR','SUPPLIER','DELIVERED_UNITS','FATALITIES','SIDE_B','EVENTS','OTHER']},
        'object':string,'filters':filters})
    # Bind legal parameter names to each supported semantic signature during
    # generation. A globally legal key is not necessarily legal for this action.
    branches=[]
    for (source,operation,measure),spec in MAP.items():
        if operation=='LOOKUP':names=('supplier','designation');needed=list(names)
        elif operation=='EARLIEST_AFTER':names=('designation','year_gt');needed=list(names)
        elif source=='SIPRI':names=('designation','delivery_year');needed=['designation']
        else:names=('year',);needed=['year']
        branch=copy.deepcopy(requirement)
        branch['properties'].update(source={'type':'string','enum':[source]},operation={'type':'string','enum':[operation]},
                         measure={'type':'string','enum':[measure]},filters={'type':'object','additionalProperties':False,
                         'properties':{name:filters['properties'][name] for name in names},'required':needed})
        branches.append(branch)
    # Retain explicit unsupported operations and uncertain extractions. They
    # must still be stopped, not coerced to a registered near-neighbour action.
    for field,values in (('operation',['COUNT','MEAN','MEDIAN','MIN','MAX','SORT','OTHER']),
                         ('source',['OTHER']),('measure',['OTHER','EVENTS'])):
        branch=copy.deepcopy(requirement)
        branch['properties'][field]={'type':'string','enum':values}
        branches.append(branch)
    # Full objects inside anyOf: some constrained decoders ignore parent
    # properties combined with partial anyOf constraints. Do not rely on that.
    requirement={'anyOf':branches}
    calc=obj({'operation':{'type':'string','enum':['SUBTRACT','DIVIDE','OTHER']},'left':string,'right':string})
    part={'anyOf':[ref,obj({'calculation':{'type':'boolean','enum':[True]}})]}
    return obj({'status':{'type':'string','enum':['COMPLETE','UNSURE']},
        'requirements':{'type':'array','maxItems':16,'items':requirement},
        'calculation':{'anyOf':[{'type':'null'},calc]},
        'answer':obj({'parts':{'type':'array','maxItems':32,'items':part}}),
        'unsupported':{'type':'array','items':{'type':'string','enum':[question]}},
        'unknowns':{'type':'array','items':string}})

def parse(obj,question):
    try:
        if not isinstance(obj,dict) or set(obj)!={'status','requirements','calculation','answer','unsupported','unknowns'}: raise ValueError('WITNESS_SCHEMA')
        if obj['status'] not in ('COMPLETE','UNSURE') or not isinstance(obj['unknowns'],list): raise ValueError('WITNESS_STATUS')
        if not isinstance(obj['unsupported'],list) or not all(isinstance(x,str) and x and x in question for x in obj['unsupported']): raise ValueError('UNSUPPORTED_QUOTE')
        if not all(isinstance(x,str) and x.strip() for x in obj['unknowns']): raise ValueError('UNKNOWNS_SCHEMA')
        # An explicit uncertain result is a partial semantic extraction. Its
        # incomplete slots must never be used for execution, nor misreported
        # as a complete witness. Keep raw partial fields in the model log.
        if obj['status']=='UNSURE' and (obj['unknowns'] or obj['unsupported']):
            if not isinstance(obj['requirements'],list) or len(obj['requirements'])>16: raise ValueError('PARTIAL_REQUIREMENTS_SCHEMA')
            return {'status':'VALID','code':'EXPLICIT_UNCERTAINTY_PARTIAL_FIELDS_NOT_USED'}
        reqs=obj['requirements']; ids=set()
        if not isinstance(reqs,list) or len(reqs)>16: raise ValueError('REQUIREMENTS_SCHEMA')
        for r in reqs:
            required={'id','source','operation','measure','object','filters'}
            if not isinstance(r,dict) or set(r) not in (required,required|{'quote'}): raise ValueError('REQUIREMENT_SCHEMA')
            if not isinstance(r['id'],str) or not r['id'] or r['id'] in ids: raise ValueError('REQUIREMENT_ID')
            ids.add(r['id'])
            if any(not isinstance(r[k],str) or not r[k].strip() for k in ('source','operation','measure','object')) or not isinstance(r['filters'],dict): raise ValueError('REQUIREMENT_FIELDS')
            if 'quote' in r and (not isinstance(r['quote'],str) or not r['quote'] or r['quote'] not in question): raise ValueError('REQUIREMENT_FIELDS')
            for value in r['filters'].values():
                if isinstance(value,dict) and (set(value)!={'requirement'} or not isinstance(value['requirement'],str)): raise ValueError('FILTER_REFERENCE')
                elif not isinstance(value,dict) and type(value) not in (str,int): raise ValueError('FILTER_TYPE')
        for r in reqs:
            if any(isinstance(v,dict) and v['requirement'] not in ids for v in r['filters'].values()): raise ValueError('MISSING_REQUIREMENT_REFERENCE')
        calc=obj['calculation']
        if calc is not None:
            if not isinstance(calc,dict) or set(calc)!={'operation','left','right'} or not isinstance(calc['operation'],str): raise ValueError('CALCULATION_SCHEMA')
            if calc['left'] not in ids or calc['right'] not in ids: raise ValueError('CALCULATION_REFERENCE')
        answer=obj['answer']
        if not isinstance(answer,dict) or set(answer)!={'parts'} or not isinstance(answer['parts'],list): raise ValueError('ANSWER_SCHEMA')
        if len(answer['parts'])>32: raise ValueError('ANSWER_BOUNDS')
        for part in answer['parts']:
            if isinstance(part,str):
                separator=explicit_separator(question)
                grounded_separator=separator is not None and part.strip()==separator
                if not part or (part not in question and not grounded_separator): raise ValueError('ANSWER_LITERAL_NOT_GROUNDED')
                continue
            if not isinstance(part,dict): raise ValueError('ANSWER_PART')
            if set(part)=={'requirement'} and part['requirement'] in ids: continue
            if part=={'calculation':True} and calc is not None: continue
            raise ValueError('ANSWER_REFERENCE')
        if obj['status']=='COMPLETE' and not obj['unsupported'] and not obj['unknowns'] and (not reqs or not answer['parts']): raise ValueError('EMPTY_COMPLETE_WITNESS')
        return {'status':'VALID','code':'WITNESS_PARSED'}
    except (ValueError,TypeError,KeyError) as exc:
        return {'status':'INVALID','code':str(exc)}

def normalized(v):
    return ' '.join(v.casefold().split()) if isinstance(v,str) else v


def canonicalize_filter_names(obj):
    """One unambiguous namespace alias, never equality-to-boundary conversion."""
    result=copy.deepcopy(obj);audit=[]
    for r in result['requirements']:
        fields=r['filters']
        if (r['source'],r['operation'],r['measure'])!=('SIPRI','SUM','DELIVERED_UNITS'):continue
        if 'year' not in fields or 'delivery_year' in fields or 'year_gt' in fields or type(fields['year']) is not int:continue
        fields['delivery_year']=fields.pop('year')
        audit.append({'requirement':r['id'],'input':'year','canonical':'delivery_year',
                      'basis':'SIPRI SUM exact calendar-year namespace; value preserved'})
    return result,audit

def canonicalize_measures(obj):
    """Only registry-derived output-name aliases; never rewrite operations."""
    obj=copy.deepcopy(obj);audit=[]
    for r in obj['requirements']:
        key=(r['source'],r['operation'],r['measure'])
        if key in MAP:continue
        candidates=[sig for sig,spec in MAP.items() if sig[:2]==key[:2] and spec[1]==r['measure']]
        if len(candidates)==1:
            audit.append({'requirement':r['id'],'field':'measure','input':r['measure'],'canonical':candidates[0][2],
                          'basis':'same source/operation and exact registered output field'})
            r['measure']=candidates[0][2]
    return obj,audit

def canonicalize_literals(obj):
    obj=copy.deepcopy(obj);audit=[]
    if not isinstance(obj,dict):return obj,audit
    parts=(obj.get('answer') or {}).get('parts') if isinstance(obj.get('answer'),dict) else None
    if isinstance(parts,list):
        for i,part in enumerate(parts):
            if isinstance(part,dict) and set(part)=={'literal'} and isinstance(part['literal'],str):
                parts[i]=part['literal'];audit.append({'index':i,'input':part,'canonical':part['literal'],'basis':'explicit literal string wrapper'})
    return obj,audit


def explicit_separator(question):
    """Recognize only positive, unambiguous terminal punctuation directives."""
    markers=re.findall(r'\bseparated\s+by\b|\bSeparate\s+consecutive\s+results\b',question,re.IGNORECASE)
    if len(markers)!=1:return None
    token=r'''(?:([|;/,:])|"([|;/,:])"|'([|;/,:])')'''
    patterns=(r'(?:^|[,;]\s*)separated\s+by\s+'+token+r'\s*(?:in this order\s*)?[.!?]?\s*$',
              r'(?:^|[.!?]\s+)Separate\s+consecutive\s+results\s+with\s+the\s+literal\s+'+token+r'\s+character\s*[.!?]?\s*$')
    for pattern in patterns:
        match=re.search(pattern,question,re.IGNORECASE)
        if match:return next(g for g in match.groups() if g is not None)
    return None


def normalize_explicit_separator(question, obj):
    """Recover only an omitted uniform layout from an explicit QUESTION clause.

    Does not inspect the candidate plan, add/reorder factual references, change
    explicit literals, or handle ambiguous/partial layouts. Unsupported syntax
    stays with the existing strict comparison, rather than guessing a layout.
    """
    audit=[]
    parts=obj['answer']['parts']
    if obj['calculation'] is not None or len(parts)<2:
        return obj,audit
    separator=explicit_separator(question)
    if separator is None:return obj,audit
    result=copy.deepcopy(obj)
    if all(isinstance(p,dict) and set(p)=={'requirement'} for p in parts):
        expanded=[]
        for part in parts:
            if expanded:expanded.append(separator)
            expanded.append(copy.deepcopy(part))
    else:
        # Existing wrong literals are never overwritten; partial layouts are
        # not guessed. Only whitespace around the exact requested separator.
        expanded=[p.strip() if isinstance(p,str) and p.strip()==separator else copy.deepcopy(p) for p in parts]
    if expanded==parts:return obj,audit
    result['answer']['parts']=expanded
    audit.append({'kind':'EXPLICIT_QUESTION_SEPARATOR',
                  'basis':'single positive terminal punctuation directive in QUESTION; no plan input',
                  'separator':separator,
                  'original_parts':copy.deepcopy(parts),'normalized_parts':copy.deepcopy(expanded)})
    return result,audit


def preflight(question,plan,witness,reg,extension):
    out={'allow':False,'query_execution_started':False}
    witness,literal_audit=canonicalize_literals(witness);out['serialization_aliases']=literal_audit
    parsed=parse(witness,question);out['witness_validation']=parsed
    if parsed['status']!='VALID': out.update(category='TECHNICAL_FAILURE',reason=parsed['code']);return out
    if witness['status']=='UNSURE' or witness['unknowns']: out.update(category='CLARIFY',reason='REQUIREMENTS_UNCERTAIN');return out
    if witness['unsupported']: out.update(category='UNSUPPORTED',reason='UNSUPPORTED_REQUEST',unsupported=witness['unsupported']);return out
    out['question_binding']={'sha256':hashlib.sha256(question.encode('utf-8')).hexdigest(),
                             'scope':'program-side input association, not semantic proof'}
    witness,audit=canonicalize_measures(witness)
    out['measure_aliases']=audit
    witness,filter_audit=canonicalize_filter_names(witness)
    out['filter_aliases']=filter_audit
    witness,entity_audit=entity_grounding.canonicalize(witness,question)
    out['entity_aliases']=entity_audit
    plan,plan_aliases=entity_grounding.canonicalize_plan(plan,question)
    out['plan_entity_aliases']=plan_aliases
    if plan_aliases:out['normalized_plan']=plan
    witness,layout_audit=normalize_explicit_separator(question,witness)
    out['format_normalizations']=layout_audit;out['normalized_witness']=witness
    sigs={r['id']:MAP.get((r['source'],r['operation'],r['measure'])) for r in witness['requirements']}
    if any(v is None for v in sigs.values()): out.update(category='UNSUPPORTED',reason='QUERY_CAPABILITY_MISSING');return out
    for r in witness['requirements']:
        action,_,_,_,_,objparam=sigs[r['id']]
        params=reg['actions'][action]['params'];allowed=set(params)-{objparam}
        needed={k for k,p in params.items() if p.get('required')}-{objparam}
        if set(r['filters'])-allowed or not needed.issubset(r['filters']):
            out.update(category='INVALID_WITNESS',reason='FILTER_KEYS');return out
    calc=witness['calculation']
    if calc and (calc['operation'] not in ('SUBTRACT','DIVIDE') or 'compute.'+calc['operation'].lower() not in reg['actions']):
        out.update(category='UNSUPPORTED',reason='CALCULATION_CAPABILITY_MISSING');return out
    if isinstance(plan,dict) and plan.get('unplannable') is True:
        out.update(category='PLAN_REFUSAL',reason='MODEL_UNPLANNABLE');return out
    structure=extension.validate(plan,reg);out['validation']=structure
    if structure['status']!='VALID': out.update(category='INVALID_PLAN',reason=structure['code']);return out
    if plan['question']!=question: out.update(category='INVALID_PLAN',reason='QUESTION_CHANGED');return out
    reqs={r['id']:r for r in witness['requirements']};steps=plan['steps'];byid={s['id']:s for s in steps};memo={}
    def candidates(rid,trail=()):
        if rid in memo: return memo[rid]
        if rid in trail: raise ValueError('CYCLIC_REQUIREMENT')
        r=reqs[rid];action,output,_,_,_,objparam=sigs[rid]
        expected={objparam:r['object'],**r['filters']}
        values=set()
        for step in steps:
            if step['action']!=action or set(step['arguments'])!=set(expected): continue
            good=True
            for key,wanted in expected.items():
                actual=step['arguments'][key]
                if isinstance(wanted,dict):
                    valid=candidates(wanted['requirement'],trail+(rid,))
                    if not isinstance(actual,dict) or (actual.get('ref_step'),actual.get('ref_output')) not in valid: good=False;break
                elif type(wanted) is not type(actual) or normalized(wanted)!=normalized(actual): good=False;break
            if good: values.add((step['id'],output))
        memo[rid]=values;return values
    try:
        for rid in reqs:
            if not candidates(rid): out.update(category='PLAN_MISMATCH',reason='INSTANCE_OR_DEPENDENCY_MISSING',requirement_id=rid);return out
    except (ValueError,KeyError,TypeError) as exc:
        out.update(category='INVALID_WITNESS',reason=str(exc));return out
    query_ids={s['id'] for s in steps if s['action'] not in ('compose.concat','compute.subtract','compute.divide')}
    covered={sid for values in memo.values() for sid,_ in values}
    if not query_ids.issubset(covered): out.update(category='PLAN_MISMATCH',reason='UNREQUESTED_QUERY');return out
    out['matches']={rid:[{'step_id':sid,'output':field} for sid,field in sorted(values)] for rid,values in memo.items()}
    if calc:
        terminal=steps[-1]
        if terminal['action']!='compute.'+calc['operation'].lower(): out.update(category='PLAN_MISMATCH',reason='CALCULATION_OPERATION');return out
        for side in ('left','right'):
            ref=terminal['arguments'][side]
            if (ref['ref_step'],ref['ref_output']) not in memo[calc[side]]: out.update(category='PLAN_MISMATCH',reason='CALCULATION_OPERAND_'+side.upper());return out
        if witness['answer']['parts']!=[{'calculation':True}] or plan['answer']!={'ref_step':terminal['id'],'ref_output':'result'}:
            out.update(category='PLAN_MISMATCH',reason='ANSWER_PROJECTION');return out
    else:
        if any(s['action'].startswith('compute.') for s in steps): out.update(category='PLAN_MISMATCH',reason='UNREQUESTED_CALCULATION');return out
        def flatten(ref):
            step=byid[ref['ref_step']]
            if step['action']!='compose.concat': return [(ref['ref_step'],ref['ref_output'])]
            parts=[]
            for v in step['arguments']['items']:
                parts.extend(flatten(v) if isinstance(v,dict) else [v])
            return parts
        parts=flatten(plan['answer']);expected=witness['answer']['parts']
        separator=explicit_separator(question)
        out['plan_format_normalizations']=[]
        for i,part in enumerate(parts):
            if separator is not None and isinstance(part,str) and part.strip()==separator and part!=separator:
                out['plan_format_normalizations'].append({'index':i,'input':part,'canonical':separator,
                    'basis':'whitespace around explicit punctuation only; execution plan not changed'})
                parts[i]=separator
        if len(parts)!=len(expected): out.update(category='PLAN_MISMATCH',reason='ANSWER_COMPONENT_COUNT');return out
        for actual,wanted in zip(parts,expected):
            if isinstance(wanted,str): good=isinstance(actual,str) and actual==wanted
            else: good=isinstance(actual,tuple) and actual in memo[wanted['requirement']]
            if not good: out.update(category='PLAN_MISMATCH',reason='ANSWER_COMPONENT_OR_ORDER');return out
    out.update(allow=True,category='ALLOW',reason='INSTANCES_DEPENDENCIES_AND_ANSWER_MATCH',mode='S1' if calc else 'S0')
    return out

def r3_task(witness):
    """Adapt instance witness to existing bounded R3; unsupported stays unknown."""
    exprs=[];byid={r['id']:r for r in witness['requirements']}
    for r in witness['requirements']:
        _,_,measure,stat,unit,_=MAP[(r['source'],r['operation'],r['measure'])]
        filters={}
        for k,v in r['filters'].items():
            if isinstance(v,dict):
                upstream=byid[v['requirement']]
                field=MAP[(upstream['source'],upstream['operation'],upstream['measure'])][1]
                filters[k]={'ref_expr':v['requirement'],'ref_output':field}
            else: filters[k]=v
        exprs.append({'id':r['id'],'source':r['source'],'measure':measure,'statistic':stat,'unit':unit,'object':r['object'],'filters':filters})
    return {'extraction_status':'COMPLETE','expressions':exprs,'calculation':witness['calculation'],
            'answer':{'ref':'calculation'},'unknowns':[]}

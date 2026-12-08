"""Minimal registry/compiler facade; the original six-tool compiler is read-only."""
import copy
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
ARITHMETIC={'compute.subtract':'SUBTRACT','compute.divide':'DIVIDE'}

def base_registry():
    return json.loads((HERE/'base_registry.json').read_text(encoding='utf-8'))

def registry(enabled=True):
    result=base_registry()
    result['extension_version']='r77-minimal-v1.6'
    if enabled:
        for action,op in ARITHMETIC.items():
            result['actions'][action]={'source':'EXECUTOR','operation':op,
                'semantics':'Exactly left minus right, including negative values.' if op=='SUBTRACT' else 'Exact left/right; zero denominator is undefined.',
                'params':{side:{'type':'number','required':True,'accepts_reference':True,'reference_output_type':'number','reference_only':True} for side in ('left','right')},
                'outputs':{'result':{'type':'number','plan_field':'result'}},'terminal_only':True}
    return result

def planner_prefix(enabled=True):
    raw=(HERE/'base_prefix.txt').read_text(encoding='utf-8')
    if not enabled: return raw
    text='''ADDITIONAL TERMINAL ACTIONS in this isolated extension:
- compute.subtract: arguments left and right are references to earlier numeric outputs; result is signed left minus right.
- compute.divide: arguments left and right are references to earlier numeric outputs; result is exact left/right; executor checks zero denominator.
Use at most one such action, as the final step; answer references its result. Original six tools remain unchanged. Do not substitute concat for arithmetic. Unknown database availability is not a reason to omit a structurally expressible query. ABS, mean, median, multiplication, percentage conversion and rounding are NOT supported by this extension; preserve the requested task and declare unplannable instead of silently simplifying it. Ambiguous operands or order require unplannable. Ordinary signed subtraction is allowed; a negated instruction not to take an absolute value does not request ABS.
For fictional Zedland totals in 1902 minus 1901, query both years and use compute.subtract with left referencing 1902 and right 1901. Never supply computed facts.

'''
    anchor='WHAT YOU MUST NOT WRITE:'
    if raw.count(anchor)!=1: raise ValueError('BASE_PREFIX_CHANGED')
    return raw.replace(anchor,text+anchor,1)

def references(v):
    if isinstance(v,dict) and set(v)=={'ref_step','ref_output'}: yield v
    elif isinstance(v,dict):
        for x in v.values(): yield from references(x)
    elif isinstance(v,list):
        for x in v: yield from references(x)

def _validate(plan,reg):
    def fail(code): return {'status':'INVALID','code':code}
    if not isinstance(plan,dict) or set(plan)!={'ir_version','question','steps','answer'}: return fail('IR_ENVELOPE')
    if plan['ir_version']!=reg['ir_version'] or not isinstance(plan['question'],str): return fail('IR_VERSION_OR_QUESTION')
    steps=plan['steps']
    if not isinstance(steps,list) or not 1<=len(steps)<=24: return fail('IR_STEPS')
    seen={}; calcs=[]
    for i,step in enumerate(steps):
        if not isinstance(step,dict) or set(step)!={'id','action','arguments'}: return fail('STEP_SCHEMA')
        sid,action,args=step['id'],step['action'],step['arguments']
        if not isinstance(sid,str) or not sid or sid in seen: return fail('STEP_ID')
        if not isinstance(action,str) or action not in reg['actions']: return fail('UNREGISTERED_ACTION')
        spec=reg['actions'][action];params=spec['params']
        if not isinstance(args,dict) or set(args)-set(params) or any(p.get('required') and k not in args for k,p in params.items()): return fail('ARGUMENT_KEYS')
        for name,value in args.items():
            p=params[name]; typ=p['type']
            if isinstance(value,dict):
                if set(value)!={'ref_step','ref_output'} or not p.get('accepts_reference'): return fail('REFERENCE_NOT_ALLOWED')
                prior=seen.get(value.get('ref_step')); field=value.get('ref_output')
                if not prior or field not in prior['outputs']: return fail('MISSING_OR_FORWARD_REFERENCE')
                if prior['outputs'][field]['type']!=p.get('reference_output_type',typ): return fail('REFERENCE_TYPE')
            elif p.get('reference_only'): return fail('REFERENCE_REQUIRED')
            elif typ in ('entity','text','string_literal'):
                if not isinstance(value,str) or not value.strip(): return fail('ARGUMENT_TYPE')
            elif typ in ('int','number'):
                if type(value) is not int: return fail('ARGUMENT_TYPE')
            elif typ=='list':
                if not isinstance(value,list) or len(value)<p.get('min_items',0): return fail('ARGUMENT_LIST')
                for v in value:
                    if isinstance(v,str): continue
                    if not isinstance(v,dict) or set(v)!={'ref_step','ref_output'}: return fail('LIST_REFERENCE')
                    prior=seen.get(v.get('ref_step'))
                    if not prior or v.get('ref_output') not in prior['outputs']: return fail('LIST_REFERENCE')
            else: return fail('UNKNOWN_PARAMETER_TYPE')
        if action in ARITHMETIC:
            if i!=len(steps)-1: return fail('ARITHMETIC_NOT_TERMINAL')
            calcs.append(step)
        seen[sid]=spec
    if len(calcs)>1: return fail('MULTIPLE_CALCULATIONS')
    a=plan['answer']
    if not isinstance(a,dict) or set(a)!={'ref_step','ref_output'} or a.get('ref_step')!=steps[-1]['id'] or a.get('ref_output') not in seen[steps[-1]['id']]['outputs']: return fail('ANSWER_PROJECTION')
    return {'status':'VALID','code':'EXTENDED_IR_VALID','mode':'S1' if calcs else 'S0'}

def validate(plan,reg):
    try:
        return _validate(plan,reg)
    except (KeyError,TypeError,AttributeError):
        return {'status':'INVALID','code':'MALFORMED_IR'}

def compile_plan(plan,reg,executor,label):
    validation=validate(plan,reg)
    if validation['status']!='VALID': return {'compiled':False,'validation':validation}
    query=copy.deepcopy(plan); terminal=None
    if validation['mode']=='S1':
        terminal=query['steps'].pop()
        # Use original CONCAT only to capture the two raw query outputs; the
        # actual arithmetic is an explicit node executed by this facade/R3.
        capture='__minimal_capture'
        if any(s['id']==capture for s in query['steps']): return {'compiled':False,'error':'RESERVED_CAPTURE_ID'}
        query['steps'].append({'id':capture,'action':'compose.concat','arguments':{'items':[terminal['arguments']['left'],'|',terminal['arguments']['right']]}})
        query['answer']={'ref_step':capture,'ref_output':'text'}
    base=base_registry()
    v=executor.V25.validate(query,base)
    if v['status']!='VALID': return {'compiled':False,'base_validation':v}
    compiled=executor.V25.compile_with(executor.V25.patched_compiler(),query,label,base)
    return {'compiled':bool(compiled.get('compiled')),'validation':validation,'base_validation':v,
            'query_ir':query,'query_compilation':compiled,'terminal_calculation':terminal,
            'note':'composite compiler facade; original frozen compiler receives only six original actions'}

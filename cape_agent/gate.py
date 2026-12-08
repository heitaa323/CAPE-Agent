"""Pre-query checks used by CAPE-Agent."""
from . import extension, witness


def plan_obligations(question,plan):
    """Execution self-contract from a candidate, NOT interpretation of the question."""
    byid={s['id']:s for s in plan['steps']};needed={}
    for r in extension.references(plan):needed.setdefault(r['ref_step'],set()).add(r['ref_output'])
    ids={};reqs=[]
    for step in plan['steps']:
        if step['action'].startswith('compute.') or step['action']=='compose.concat':continue
        fields=needed.get(step['id']) or {next(iter(extension.base_registry()['actions'][step['action']]['outputs']))}
        for field in sorted(fields):ids[(step['id'],field)]='p'+str(len(ids)+1)
    reverse={(spec[0],spec[1]):(sig,spec) for sig,spec in witness.MAP.items()}
    for (sid,field),rid in ids.items():
        step=byid[sid];sig,spec=reverse[(step['action'],field)];objkey=spec[-1]
        args=step['arguments'];filters={}
        for key,value in args.items():
            if key==objkey:continue
            filters[key]={'requirement':ids[(value['ref_step'],value['ref_output'])]} if isinstance(value,dict) else value
        reqs.append({'id':rid,'source':sig[0],'operation':sig[1],'measure':sig[2],'object':args[objkey],'filters':filters})
    def flatten(ref):
        step=byid[ref['ref_step']]
        if step['action']=='compose.concat':
            return [part for x in step['arguments']['items'] for part in (flatten(x) if isinstance(x,dict) else [x])]
        return [{'requirement':ids[(ref['ref_step'],ref['ref_output'])]}]
    terminal=plan['steps'][-1];calc=None
    if terminal['action'].startswith('compute.'):
        calc={'operation':terminal['action'].split('.')[-1].upper(),
              **{side:ids[(value['ref_step'],value['ref_output'])] for side,value in terminal['arguments'].items()}}
    return {'status':'COMPLETE','requirements':reqs,'calculation':calc,
            'answer':{'parts':[{'calculation':True}] if calc else flatten(plan['answer'])},'unsupported':[],'unknowns':[]}


def gate_without_full_semantics(mode,question,plan,model_witness,reg,ext):
    stop=lambda category,reason:{'allow':False,'category':category,'reason':reason,'query_execution_started':False,'ablation':mode}
    if mode=='coarse':
        parsed=witness.parse(model_witness,question)
        if parsed['status']!='VALID':return stop('TECHNICAL_FAILURE',parsed['code'])
        if model_witness['status']=='UNSURE' or model_witness['unknowns']:return stop('CLARIFY','REQUIREMENTS_UNCERTAIN')
        if model_witness['unsupported']:return stop('UNSUPPORTED','UNSUPPORTED_REQUEST')
    if isinstance(plan,dict) and plan.get('unplannable') is True:return stop('PLAN_REFUSAL','MODEL_UNPLANNABLE')
    structure=ext.validate(plan,reg)
    if structure['status']!='VALID':return stop('INVALID_PLAN',structure['code'])
    if plan['question']!=question:return stop('INVALID_PLAN','QUESTION_CHANGED')
    if mode=='coarse':
        offered={sig for s in plan['steps'] for sig,spec in witness.MAP.items() if spec[0]==s['action']}
        for req in model_witness['requirements']:
            if (req['source'],req['operation'],req['measure']) not in offered:return stop('PLAN_MISMATCH','REQUEST_PLAN_OPERATION_KIND_MISMATCH')
        calc=model_witness['calculation']
        if calc and not any(s['action']=='compute.'+calc['operation'].lower() for s in plan['steps']):return stop('PLAN_MISMATCH','CALCULATION_OPERATION_KIND_MISMATCH')
    try:
        derived=plan_obligations(question,plan)
        gate=witness.preflight(question,plan,derived,reg,ext)
    except (ValueError,KeyError,TypeError) as exc:return stop('ADAPTER_FAILURE','PLAN_SELF_CONTRACT:'+str(exc))
    gate['ablation']=mode;gate['self_contract_not_question_semantics']=True
    return gate

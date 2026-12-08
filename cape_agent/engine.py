"""Real pre-query gate and existing six-tool execution plus certified arithmetic."""
import copy
import time
from . import extension, sipri_audit, witness

def execute(question,plan,requirements,reg,executor,scope,store,label,r2,r3,ucdp_audit,events=None,*,preflight=witness.preflight):
    events=[] if events is None else events
    def event(name,**fields): events.append({'sequence':len(events),'event':name,'monotonic':time.monotonic(),**fields})
    event('PREFLIGHT_STARTED')
    gate=preflight(question,plan,requirements,reg,extension)
    result={'gate':gate,'query_execution_started':False,'request_accepted':False,'events':events}
    if not gate['allow']:
        event('PREFLIGHT_STOPPED',category=gate['category'],reason=gate['reason'])
        result.update(outcome=gate['category'],reason=gate['reason']);return result
    # Execute exactly the spelling-grounded copy that passed verification;
    # never verify a repaired copy and then execute the original bad label.
    plan=gate.get('normalized_plan',plan)
    static=None
    if gate['mode']=='S1':
        task=witness.r3_task(gate['normalized_witness']);static=r3.check_static(task,plan,extension.base_registry())
        result['task']=task;result['static']=static
        if static['status']!='VALID':
            event('STATIC_STOPPED',reason=static['code']);result.update(outcome='STATIC_'+static['status'],reason=static['code']);return result
        certifiable={'ucdp.sum_fatalities','sipri.first_delivery_after','sipri.lookup_delivery_year'}
        if any(m['action'] not in certifiable for m in static['all_requirements']):
            event('STATIC_STOPPED',reason='UNCERTIFIABLE_SCOPE');result.update(outcome='UNCERTIFIABLE_SCOPE');return result
        if static['operands']['left']['semantic_contract']!=static['operands']['right']['semantic_contract']:
            event('STATIC_STOPPED',reason='INCOMPATIBLE_OPERAND_SEMANTICS');result.update(outcome='PLAN_MISMATCH',reason='INCOMPATIBLE_OPERAND_SEMANTICS');return result
    try:
        compiled=extension.compile_plan(plan,reg,executor,label);result['compilation']=compiled
    except Exception as exc:
        event('COMPILE_TECHNICAL_FAILURE',reason=repr(exc));result.update(outcome='TECHNICAL_FAILURE',reason=repr(exc));return result
    if not compiled['compiled']:
        event('COMPILE_STOPPED');result['outcome']='COMPILE_FAILURE';return result
    result['request_accepted']=True
    event('PREFLIGHT_PASSED')
    try:
        event('QUERY_STARTED');result['query_execution_started']=True
        trace=executor.V25.execute(compiled['query_compilation']['plan'],label)
        event('QUERY_FINISHED',status=trace.get('status'))
        result['trace']=trace
        result['execution_class']=r2.execution_failure(compiled['base_validation'],compiled['query_compilation'],trace)
        bundle=r2.package(compiled['query_ir'],extension.base_registry(),compiled['query_compilation']['plan'],trace,scope)
        result['evidence']=bundle
        if trace['status']!='PASS':
            result.update(outcome='DATA_FAILURE',reason=result['execution_class']['status']);return result
        if gate['mode']=='S0':
            result.update(outcome='ANSWER',answer=trace.get('actual_answer'),certification_scope='observed_trace_only')
            event('ANSWER_RETURNED');return result
        records=bundle['evidence']
        ucdp=[r for r in records if r['action']=='ucdp.sum_fatalities']
        sipri=[r for r in records if r['source']=='SIPRI' and r['measure']=='DELIVERY_YEAR']
        certs=ucdp_audit.certify(ucdp,store.ucdp_path)
        certs.update(sipri_audit.certify(sipri,store.sipri_path,r3.evidence_digest))
        result['certifications']=list(certs.values())
        event('EVIDENCE_CERTIFIED',outputs=len(certs))
        dynamic=r3.check_dynamic(static,bundle,certs);result['dynamic']=dynamic
        if dynamic['status']!='PASS':
            result.update(outcome='CALCULATION_'+dynamic['status'],reason=dynamic['code']);return result
        result['answer']=r3.render_exact(dynamic['result'])
        result['calculation_evidence']={'action':plan['steps'][-1]['action'],'inputs':copy.deepcopy(dynamic['derivation']),
                                        'result':copy.deepcopy(dynamic['result']),'provenance':'certified_query_outputs_and_deterministic_R3_arithmetic'}
        result['outcome']='ANSWER';event('ANSWER_RETURNED');return result
    except ValueError as exc:
        event('EVIDENCE_OR_CALCULATION_STOPPED',reason=str(exc));result.update(outcome='EVIDENCE_UNVERIFIED',reason=str(exc));return result
    except Exception as exc:
        event('TECHNICAL_FAILURE',reason=repr(exc));result.update(outcome='TECHNICAL_FAILURE',reason=repr(exc));return result

"""CAPE R2: evidence from already validated, compiled and executed S0 plans.

This module performs no data access, LLM call, arithmetic, or semantic gate.
It requires the captured plan and trace from the SAME execution. Unknown quality
and coverage are deliberately not upgraded to verified.
"""
from __future__ import annotations

import copy
import hashlib
import json
from typing import Any


class EvidenceError(ValueError):
    pass


# These descriptions are declarations tied to the reviewed S0 registry and
# executor; they are not claims independently measured from the data rows.
SEMANTICS = {
    ('sipri.lookup_delivery_year', 'delivery_year'): ('DELIVERY_YEAR', 'SINGLE_RECORD', 'calendar_year'),
    ('sipri.first_delivery_after', 'unique_supplier'): ('SUPPLIER', 'ARGMIN_YEAR_UNIQUE_SUPPLIER', 'entity'),
    ('sipri.first_delivery_after', 'first_delivery_year'): ('DELIVERY_YEAR', 'ARGMIN_YEAR', 'calendar_year'),
    ('sipri.sum_delivered', 'delivered_quantity'): ('DELIVERED_QUANTITY', 'SUM_NUMBERS_DELIVERED', 'delivered_units'),
    ('ucdp.unique_side_b', 'unique_side_b'): ('SIDE_B', 'UNIQUE_NON_GENERIC', 'entity'),
    ('ucdp.sum_fatalities', 'fatality_total'): ('FATALITIES', 'SUM_BEST', 'persons'),
    ('compose.concat', 'text'): ('COMPOSITE', 'CONCAT', 'text'),
}


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def _equal(a: Any, b: Any) -> bool:
    return type(a) is type(b) and a == b


def _refs(value: Any):
    if isinstance(value, dict) and set(value) == {'ref_step', 'ref_output'}:
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _refs(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _refs(item)


def package(ir: dict, registry: dict, compiled: dict, trace: dict, scope: dict) -> dict:
    """Produce evidence from a same-run IR, compiler result and executor trace.

    Checks identity, observed references and projection; quality/coverage remain
    unknown. It is not an independent proof the tool implements its contract.
    """
    planned = ir.get('steps') or []
    steps = compiled.get('steps') or []
    observed = trace.get('steps') or []
    if len(planned) != len(steps):
        raise EvidenceError('PLAN_LENGTH_MISMATCH')
    if len({s.get('id') for s in planned}) != len(planned):
        raise EvidenceError('DUPLICATE_STEP_ID')
    if trace.get('status') not in ('PASS', 'FAIL'):
        raise EvidenceError('UNEXPECTED_TRACE_STATUS')
    if len(observed) > len(steps) or (trace['status'] == 'PASS' and len(observed) != len(steps)):
        raise EvidenceError('TRACE_LENGTH_MISMATCH')
    expected_hash = {'sipri': scope['sipri_sha256'], 'ucdp': scope['ucdp_sha256']}
    if trace.get('snapshot_sha256') != expected_hash:
        raise EvidenceError('SNAPSHOT_MISMATCH')
    if trace.get('status') == 'FAIL' and not trace.get('errors'):
        raise EvidenceError('MISSING_FAILURE_DETAILS')
    evidence: dict[tuple[str, str], dict] = {}
    bindings: dict[str, tuple[str, str]] = {}
    records = []
    for index, actual in enumerate(observed):
        source_step, plan_step = planned[index], steps[index]
        step_id, action = source_step['id'], source_step['action']
        spec = registry['actions'].get(action)
        if spec is None or actual.get('step_id') != step_id or plan_step.get('step_id') != step_id:
            raise EvidenceError('STEP_MISMATCH')
        if (actual.get('source'), actual.get('operation')) != (spec['source'], spec['operation']):
            raise EvidenceError('OBSERVED_OPERATION_MISMATCH')
        if (plan_step.get('source'), plan_step.get('operation')) != (spec['source'], spec['operation']):
            raise EvidenceError('COMPILED_OPERATION_MISMATCH')
        dependencies = []
        for ref in _refs(source_step.get('arguments', {})):
            key = (ref['ref_step'], ref['ref_output'])
            if key not in evidence:
                raise EvidenceError('MISSING_DEPENDENCY_EVIDENCE')
            dependencies.append({'step_id': key[0], 'output_field': key[1]})
        # Resolve the exact compiled inputs against prior output bindings. This
        # detects a mismatched IR/compiled plan and verifies observed values.
        def resolved(v):
            if isinstance(v, str) and v.startswith('$'):
                key = bindings.get(v[1:])
                if key is None:
                    raise EvidenceError('MISSING_COMPILED_BINDING')
                return evidence[key]['value']
            if isinstance(v, dict):
                return {k: resolved(x) for k, x in v.items()}
            if isinstance(v, list):
                return [resolved(x) for x in v]
            return v
        def ir_ref_check(value):
            for ref in _refs(value):
                key = (ref['ref_step'], ref['ref_output'])
                variable = evidence[key]['trace_variable']
                if variable == 'answer':
                    raise EvidenceError('ANSWER_USED_AS_INTERMEDIATE')
                yield '$' + variable
        compiled_input = plan_step.get('inputs') if action == 'compose.concat' else (plan_step.get('constraints') or {})
        def compile_value(v):
            if isinstance(v, dict) and set(v) == {'ref_step', 'ref_output'}:
                key = (v['ref_step'], v['ref_output'])
                return '$' + evidence[key]['trace_variable']
            if isinstance(v, list):
                return [compile_value(x) for x in v]
            return v
        if action == 'compose.concat':
            expected_compiled = compile_value(source_step['arguments']['items'])
        else:
            expected_compiled = {}
            for name, value in (source_step.get('arguments') or {}).items():
                param = spec['params'][name]
                converted = compile_value(value)
                if param.get('lower_bound') and not isinstance(value, dict):
                    converted = {'operator': 'gt', 'value': value}
                expected_compiled[spec['constraint_param_map'][name]] = converted
        if not _equal(expected_compiled, compiled_input):
            raise EvidenceError('COMPILED_ARGUMENT_MISMATCH')
        # Verify each IR reference occurs in its own compiled argument position,
        # rather than merely elsewhere in the plan.
        for arg_name, arg_value in (source_step.get('arguments') or {}).items():
            target = compiled_input if arg_name == spec.get('inputs_param') else compiled_input.get(spec.get('constraint_param_map', {}).get(arg_name))
            expected_refs = list(ir_ref_check(arg_value))
            def dollar_vars(v):
                if isinstance(v, str) and v.startswith('$'):
                    yield v
                elif isinstance(v, list):
                    for x in v: yield from dollar_vars(x)
                elif isinstance(v, dict):
                    for x in v.values(): yield from dollar_vars(x)
            if expected_refs != list(dollar_vars(target)):
                raise EvidenceError('COMPILED_REFERENCE_MISMATCH')
        expected_inputs = resolved(compiled_input)
        actual_inputs = actual.get('resolved_inputs')
        if action == 'compose.concat':
            expected_inputs = {'args': expected_inputs}
        if not _equal(expected_inputs, actual_inputs):
            raise EvidenceError('RESOLVED_INPUT_MISMATCH')
        outputs = spec.get('outputs') or {}
        reverse = {entry['plan_field']: field for field, entry in outputs.items()}
        if len(reverse) != len(outputs):
            raise EvidenceError('AMBIGUOUS_REGISTRY_OUTPUT')
        project = plan_step.get('project') or {}
        projected_vars = set()
        for plan_field, declaration in project.items():
            if plan_field not in reverse or not isinstance(declaration, str) or ':' not in declaration:
                raise EvidenceError('INVALID_PROJECTION')
            field = reverse[plan_field]
            variable = declaration.split(':', 1)[0]
            if not variable or variable in bindings or variable in projected_vars:
                raise EvidenceError('DUPLICATE_OUTPUT_BINDING')
            projected_vars.add(variable)
            if variable not in (actual.get('outputs') or {}):
                raise EvidenceError('MISSING_OBSERVED_OUTPUT')
            value = actual['outputs'][variable]
            key = (step_id, field)
            measure, statistic, unit = SEMANTICS.get((action, field), ('UNKNOWN', 'UNKNOWN', 'UNKNOWN'))
            record = {'id': step_id + ':' + field, 'step_id': step_id, 'action': action,
                      'output_field': field, 'plan_field': plan_field, 'trace_variable': variable,
                      'value': value, 'value_type': type(value).__name__,
                      'source': actual['source'], 'operation': actual['operation'],
                      'resolved_inputs': copy.deepcopy(actual_inputs),
                      'snapshot_sha256': copy.deepcopy(expected_hash),
                      'record_locators': copy.deepcopy(actual.get('record_locators')),
                      'record_ids': copy.deepcopy(actual.get('record_ids')),
                      'query_fingerprint': actual.get('query_fingerprint'),
                      'cardinality_observed': actual.get('cardinality_observed'),
                      'dependencies': copy.deepcopy(dependencies),
                      'field_provenance': {'value': 'observed_trace', 'resolved_inputs': 'observed_trace',
                                           'source_operation': 'observed_trace_and_registry',
                                           'output_mapping': 'registry_and_compiled_plan',
                                           'dependencies': 'validated_ir_and_compiled_plan',
                                           'measure_statistic_unit': 'reviewed_s0_tool_contract'},
                      'quality': 'UNKNOWN', 'coverage': 'UNKNOWN', 'measure': measure,
                      'statistic': statistic, 'unit': unit}
            if action == 'compose.concat':
                record['ordered_parts'] = [
                    {'kind': 'reference', 'step_id': v['ref_step'], 'output_field': v['ref_output']}
                    if isinstance(v, dict) and set(v) == {'ref_step', 'ref_output'}
                    else {'kind': 'literal', 'value': v} for v in source_step['arguments']['items']]
            evidence[key] = record
            bindings[variable] = key
            records.append(record)
        if set(actual.get('outputs') or {}) != projected_vars:
            raise EvidenceError('UNPROJECTED_OBSERVED_OUTPUT')
    answer = ir.get('answer') or {}
    answer_key = (answer.get('ref_step'), answer.get('ref_output'))
    if trace['status'] == 'PASS':
        if answer_key not in evidence or evidence[answer_key]['trace_variable'] != 'answer':
            raise EvidenceError('ANSWER_MAPPING_MISMATCH')
        if not _equal(evidence[answer_key]['value'], trace.get('actual_answer')):
            raise EvidenceError('ANSWER_VALUE_MISMATCH')
    result = {'version': 'cape-r2-evidence-v0.1', 'execution_status': trace['status'],
              'raw_errors': copy.deepcopy(trace.get('errors') or []), 'evidence': records,
              'answer_ref': {'step_id': answer_key[0], 'output_field': answer_key[1]} if trace['status'] == 'PASS' else None,
              'snapshot_sha256': expected_hash, 'compiled_plan_sha256': _digest(compiled),
              'limitations': ['quality_and_coverage_unknown', 'no_natural_language_semantic_verification']}
    return result


def execution_failure(validation: dict | None, compiled: dict | None, trace: dict | None) -> dict:
    """Return conservative status while preserving original error payloads."""
    if validation is None:
        return {'status': 'TECHNICAL_FAILURE', 'reason': 'NO_VALIDATION_RESULT'}
    if validation.get('status') != 'VALID':
        return {'status': 'INVALID_PLAN', 'raw_errors': copy.deepcopy(validation.get('errors') or [])}
    if not compiled or not compiled.get('compiled'):
        return {'status': 'COMPILE_FAILURE', 'raw_errors': copy.deepcopy((compiled or {}).get('ir_errors') or [])}
    if not trace:
        return {'status': 'TECHNICAL_FAILURE', 'reason': 'NO_TRACE'}
    if trace.get('status') == 'PASS':
        return {'status': 'SUCCESS'}
    errors = trace.get('errors') or []
    if len(errors) != 1:
        return {'status': 'UNKNOWN_EXECUTION_FAILURE', 'raw_errors': copy.deepcopy(errors)}
    code = errors[0].get('code')
    if code == 'NO_RECORD': status = 'NO_DATA_OR_NO_ELIGIBLE_VALUE'
    elif code == 'AMBIGUOUS_RECORDS': status = 'AMBIGUOUS'
    else: status = 'UNKNOWN_EXECUTION_FAILURE'
    return {'status': status, 'raw_errors': copy.deepcopy(errors)}

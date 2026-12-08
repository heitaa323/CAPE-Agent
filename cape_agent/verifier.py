"""R3 bounded S1 prototype; trusted TaskSpec and execution evidence are inputs.

Not an LLM intent parser, a universal planner, or a proof of source truth.
"""
from __future__ import annotations
from fractions import Fraction
import copy
import hashlib
import json


class CheckError(ValueError):
    def __init__(self, status, code):
        self.status, self.code = status, code
        super().__init__(code)


def stop(status, code):
    raise CheckError(status, code)


def is_ref(v):
    return isinstance(v, dict) and set(v) == {'ref_step', 'ref_output'} and all(isinstance(v[k], str) and v[k] for k in v)


def refs(value):
    if is_ref(value):
        yield value
    elif isinstance(value, list):
        for v in value: yield from refs(v)
    elif isinstance(value, dict):
        for v in value.values(): yield from refs(v)


def evidence_digest(record):
    return hashlib.sha256(json.dumps(record, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def render_exact(result, *, mode='fraction', decimals=None, rounding=None, percent=False):
    """Render exact S1 number with explicit rounding, never binary floats."""
    if result.get('kind') == 'integer' and type(result.get('value')) is int:
        value = Fraction(result['value'], 1)
    elif (result.get('kind') == 'rational' and type(result.get('numerator')) is int
          and type(result.get('denominator')) is int and result['denominator'] > 0):
        value = Fraction(result['numerator'], result['denominator'])
    else:
        raise ValueError('INVALID_EXACT_RESULT')
    if percent:
        if result.get('unit') != 'dimensionless': raise ValueError('PERCENT_REQUIRES_DIMENSIONLESS')
        value *= 100
    suffix = '%' if percent else ''
    if mode == 'fraction':
        if decimals is not None or rounding is not None: raise ValueError('FRACTION_NO_ROUNDING')
        return (str(value.numerator) if value.denominator == 1 else f'{value.numerator}/{value.denominator}') + suffix
    if mode != 'decimal' or type(decimals) is not int or not 0 <= decimals <= 12 or rounding not in ('HALF_EVEN', 'HALF_UP'):
        raise ValueError('EXPLICIT_DECIMAL_POLICY_REQUIRED')
    scaled = abs(value.numerator) * (10 ** decimals)
    quotient, remainder = divmod(scaled, value.denominator)
    if remainder * 2 > value.denominator or (remainder * 2 == value.denominator and (rounding == 'HALF_UP' or quotient % 2 == 1)):
        quotient += 1
    sign = '-' if value < 0 and quotient else ''
    if decimals:
        digits = str(quotient).zfill(decimals + 1)
        return sign + digits[:-decimals] + '.' + digits[-decimals:] + suffix
    return sign + str(quotient) + suffix


# R3 supports a deliberately bounded semantic vocabulary; unknown combinations
# remain UNKNOWN, not a claim that the task is impossible in all configurations.
SPECS = {
    ('UCDP', 'FATALITIES', 'SUM_BEST'): ('ucdp.sum_fatalities', 'fatality_total', 'country', {'year': 'year'}),
    ('SIPRI', 'DELIVERY_YEAR', 'SINGLE_RECORD'): ('sipri.lookup_delivery_year', 'delivery_year', 'recipient', {'supplier': 'supplier', 'designation': 'designation'}),
    ('SIPRI', 'DELIVERY_YEAR', 'ARGMIN_YEAR'): ('sipri.first_delivery_after', 'first_delivery_year', 'recipient', {'designation': 'designation', 'year_gt': 'year_gt'}),
    ('SIPRI', 'DELIVERED_QUANTITY', 'SUM_NUMBERS_DELIVERED'): ('sipri.sum_delivered', 'delivered_quantity', 'recipient', {'designation': 'designation', 'delivery_year': 'delivery_year'}),
}
UNITS = {('UCDP', 'FATALITIES', 'SUM_BEST'): 'persons',
         ('SIPRI', 'DELIVERY_YEAR', 'SINGLE_RECORD'): 'calendar_year',
         ('SIPRI', 'DELIVERY_YEAR', 'ARGMIN_YEAR'): 'calendar_year',
         ('SIPRI', 'DELIVERED_QUANTITY', 'SUM_NUMBERS_DELIVERED'): 'delivered_units'}


def check_static(task: dict, plan: dict, registry: dict) -> dict:
    """Check S1 two-operand requirements against typed IR with explicit refs."""
    try:
        if task.get('extraction_status') != 'COMPLETE' or task.get('unknowns'):
            stop('UNKNOWN', 'TASK_REQUIREMENTS_UNKNOWN')
        exprs = task.get('expressions')
        if not isinstance(exprs, list) or not exprs:
            stop('UNKNOWN', 'EXPRESSIONS_UNKNOWN')
        req = {}
        for item in exprs:
            rid = item.get('id')
            if not isinstance(rid, str) or not rid or rid in req:
                stop('INVALID', 'INVALID_EXPRESSION_ID')
            req[rid] = item
        calc = task.get('calculation') or {}
        op = calc.get('operation')
        if op not in ('SUBTRACT', 'DIVIDE'):
            stop('UNKNOWN', 'OUTSIDE_S1_CALCULATION')
        for role in ('left', 'right'):
            if calc.get(role) not in req:
                stop('UNKNOWN', 'MISSING_OPERAND_REQUIREMENT')
        steps = plan.get('steps')
        if not isinstance(steps, list) or not steps:
            stop('INVALID', 'EMPTY_PLAN')
        by_id, position = {}, {}
        for i, step in enumerate(steps):
            sid, action = step.get('id'), step.get('action')
            if not isinstance(sid, str) or not sid or sid in by_id:
                stop('INVALID', 'DUPLICATE_STEP_ID')
            if action not in registry['actions'] and action not in ('compute.subtract', 'compute.divide'):
                stop('INVALID', 'UNREGISTERED_ACTION')
            by_id[sid], position[sid] = step, i
            arguments = step.get('arguments')
            if not isinstance(arguments, dict):
                stop('INVALID', 'INVALID_ARGUMENTS')
            if action in registry['actions']:
                params = registry['actions'][action]['params']
                if set(arguments) - set(params) or any(p.get('required') and name not in arguments for name, p in params.items()):
                    stop('INVALID', 'ARGUMENT_KEYS')
                for name, value in arguments.items():
                    param = params[name]
                    if is_ref(value):
                        if not param.get('accepts_reference'):
                            stop('INVALID', 'REFERENCE_NOT_ALLOWED')
                    elif param.get('type') in ('entity', 'text', 'string_literal'):
                        if not isinstance(value, str) or not value.strip(): stop('INVALID', 'ARGUMENT_TYPE')
                    elif param.get('type') in ('int', 'number'):
                        if type(value) is not int: stop('INVALID', 'ARGUMENT_TYPE')
                    elif param.get('type') == 'list':
                        if not isinstance(value, list) or len(value) < param.get('min_items', 0): stop('INVALID', 'ARGUMENT_TYPE')
                        if any(not is_ref(x) and not isinstance(x, str) for x in value): stop('INVALID', 'ARGUMENT_TYPE')
                    else:
                        stop('UNKNOWN', 'PARAMETER_TYPE_UNKNOWN')
            for ref in refs(arguments):
                if ref['ref_step'] not in by_id or ref['ref_step'] == sid:
                    stop('INVALID', 'MISSING_OR_FORWARD_REFERENCE')
                prior = by_id[ref['ref_step']]['action']
                outputs = {'result'} if prior in ('compute.subtract', 'compute.divide') else set(registry['actions'][prior]['outputs'])
                if ref['ref_output'] not in outputs:
                    stop('INVALID', 'INVALID_OUTPUT_REFERENCE')
            if action in registry['actions']:
                for name, value in arguments.items():
                    if is_ref(value):
                        prior = by_id[value['ref_step']]['action']
                        if prior in ('compute.subtract', 'compute.divide'):
                            stop('INVALID', 'ARITHMETIC_NOT_TERMINAL')
                        output_type = registry['actions'][prior]['outputs'][value['ref_output']]['type']
                        if output_type != params[name].get('reference_output_type', params[name].get('type')):
                            stop('INVALID', 'REFERENCE_TYPE')
        calculations = [s for s in steps if s['action'] in ('compute.subtract', 'compute.divide')]
        if len(calculations) != 1 or calculations[0] is not steps[-1]:
            stop('MISMATCH', 'S1_REQUIRES_ONE_TERMINAL_CALCULATION')
        result_step = calculations[0]
        if result_step['action'] != {'SUBTRACT': 'compute.subtract', 'DIVIDE': 'compute.divide'}[op]:
            stop('MISMATCH', 'CALCULATION_OPERATION')
        answer = plan.get('answer') or {}
        if answer != {'ref_step': result_step['id'], 'ref_output': 'result'}:
            stop('MISMATCH', 'ANSWER_PROJECTION')
        if (task.get('answer') or {}).get('ref') != 'calculation':
            stop('UNKNOWN', 'TASK_ANSWER_PROJECTION_UNKNOWN')
        args = result_step.get('arguments') or {}
        if set(args) != {'left', 'right'} or not all(is_ref(args[k]) for k in ('left', 'right')):
            stop('INVALID', 'INVALID_CALCULATION_OPERANDS')

        all_matches = []
        def match_requirement(rid, reference, visiting):
            if rid in visiting:
                stop('INVALID', 'CYCLIC_REQUIREMENT')
            item = req[rid]
            semantic_key = (item.get('source'), item.get('measure'), item.get('statistic'))
            if semantic_key not in SPECS:
                stop('UNKNOWN', 'SEMANTIC_CONTRACT_NOT_SUPPORTED')
            if item.get('unit') in (None, '', 'UNKNOWN'):
                stop('UNKNOWN', 'TASK_UNIT_UNKNOWN')
            if item['unit'] != UNITS[semantic_key]:
                stop('MISMATCH', 'TASK_UNIT_MISMATCH')
            action, output, obj_param, filter_map = SPECS[semantic_key]
            step = by_id.get(reference['ref_step'])
            if not step or step['action'] != action or reference['ref_output'] != output:
                stop('MISMATCH', 'OPERAND_ACTION_OR_OUTPUT')
            fields = item.get('filters')
            if not isinstance(fields, dict) or item.get('object') in (None, '', 'UNKNOWN'):
                stop('UNKNOWN', 'OPERAND_CONSTRAINTS_UNKNOWN')
            if any(k not in filter_map for k in fields):
                stop('UNKNOWN', 'FILTER_NOT_SUPPORTED')
            required = {'year'} if action == 'ucdp.sum_fatalities' else (
                {'supplier', 'designation'} if action == 'sipri.lookup_delivery_year' else
                {'designation', 'year_gt'} if action == 'sipri.first_delivery_after' else {'designation'})
            if not required.issubset(fields):
                stop('UNKNOWN', 'MISSING_REQUIRED_TASK_FILTER')
            expected_args = {obj_param: item['object']}
            for k, v in fields.items():
                if v is None or v == 'UNKNOWN': stop('UNKNOWN', 'FILTER_VALUE_UNKNOWN')
                expected_args[filter_map[k]] = v
            actual_args = step.get('arguments') or {}
            if set(actual_args) != set(expected_args):
                stop('MISMATCH', 'OPERAND_CONSTRAINT_KEYS')
            for key, expected in expected_args.items():
                actual = actual_args[key]
                if isinstance(expected, dict) and set(expected) == {'ref_expr', 'ref_output'}:
                    if expected['ref_expr'] not in req or not is_ref(actual):
                        stop('MISMATCH', 'DEPENDENCY_MISSING')
                    if expected['ref_output'] != actual['ref_output']:
                        stop('MISMATCH', 'DEPENDENCY_OUTPUT')
                    match_requirement(expected['ref_expr'], actual, visiting | {rid})
                elif type(actual) is not type(expected) or actual != expected:
                    stop('MISMATCH', 'OPERAND_CONSTRAINT_VALUE')
            match = {'requirement_id': rid, 'step_id': reference['ref_step'], 'output_field': output,
                    'action': action, 'arguments': copy.deepcopy(actual_args),
                    'semantic_contract': {'source': semantic_key[0], 'measure': semantic_key[1], 'statistic': semantic_key[2], 'unit': UNITS[semantic_key]},
                    'param_map': copy.deepcopy(registry['actions'][action].get('constraint_param_map', {})),
                    'lower_bounds': [k for k, v in registry['actions'][action]['params'].items() if v.get('lower_bound')]}
            all_matches.append(match)
            return match

        matched = {role: match_requirement(calc[role], args[role], set()) for role in ('left', 'right')}
        if {m['requirement_id'] for m in all_matches} != set(req):
            stop('MISMATCH', 'UNSATISFIED_REQUIREMENT')
        return {'status': 'VALID', 'code': 'STATIC_MATCH', 'operation': op,
                'calculation_step': result_step['id'], 'operands': matched, 'all_requirements': all_matches}
    except CheckError as exc:
        return {'status': exc.status, 'code': exc.code}
    except (KeyError, TypeError, AttributeError):
        return {'status': 'INVALID', 'code': 'MALFORMED_INPUT'}


def check_dynamic(static: dict, evidence_bundle: dict, certifications: dict) -> dict:
    """Compare trusted evidence; certified values must come from trusted auditor.

    The caller owns the trust boundary. A JSON string saying VERIFIED is not
    proof and must never be accepted from the LLM or user as a certification.
    """
    if static.get('status') != 'VALID':
        return {'status': 'NOT_RUN', 'code': 'STATIC_NOT_VALID'}
    if evidence_bundle.get('execution_status') != 'PASS':
        return {'status': 'UNKNOWN', 'code': 'EXECUTION_NOT_SUCCESSFUL'}
    records = {}
    for rec in evidence_bundle.get('evidence', []):
        key = (rec.get('step_id'), rec.get('output_field'))
        if key in records:
            return {'status': 'INVALID', 'code': 'DUPLICATE_EVIDENCE'}
        records[key] = rec
    values, chosen = {}, {}
    for target in static.get('all_requirements', []):
        key = (target['step_id'], target['output_field'])
        rec, cert = records.get(key), certifications.get(key)
        if not rec:
            return {'status': 'UNKNOWN', 'code': 'MISSING_OPERAND_EVIDENCE'}
        if not cert or cert.get('state') != 'VERIFIED_SNAPSHOT_INTEGER' or cert.get('evidence_id') != rec.get('id'):
            return {'status': 'UNKNOWN', 'code': 'UNCERTIFIED_EVIDENCE'}
        if cert.get('evidence_sha256') != evidence_digest(rec):
            return {'status': 'UNKNOWN', 'code': 'EVIDENCE_CERTIFICATE_MISMATCH'}
        if type(rec.get('value')) is not int or type(cert.get('value')) is not int or cert['value'] != rec['value']:
            return {'status': 'UNKNOWN', 'code': 'VALUE_NOT_CERTIFIED_INTEGER'}
        if cert.get('snapshot_sha256') != rec.get('snapshot_sha256'):
            return {'status': 'UNKNOWN', 'code': 'CERTIFICATE_SNAPSHOT_MISMATCH'}
        for field in ('source', 'measure', 'statistic', 'unit'):
            if rec.get(field) in (None, '', 'UNKNOWN'):
                return {'status': 'UNKNOWN', 'code': 'SEMANTIC_METADATA_UNKNOWN'}
        if rec.get('action') != target['action']:
            return {'status': 'MISMATCH', 'code': 'ACTUAL_ACTION_MISMATCH'}
        if any(rec.get(k) != v for k, v in target['semantic_contract'].items()):
            return {'status': 'MISMATCH', 'code': 'OPERAND_SEMANTICS_MISMATCH'}
        expected_inputs, expected_dependencies = {}, []
        for name, val in target['arguments'].items():
            if is_ref(val):
                dep_key = (val['ref_step'], val['ref_output'])
                dep = records.get(dep_key)
                if not dep:
                    return {'status': 'UNKNOWN', 'code': 'MISSING_DEPENDENCY_EVIDENCE'}
                expected_dependencies.append({'step_id': dep_key[0], 'output_field': dep_key[1]})
                value = dep['value']
            else:
                value = val
                if name in target['lower_bounds']:
                    value = {'operator': 'gt', 'value': val}
            expected_inputs[target['param_map'][name]] = value
        if rec.get('resolved_inputs') != expected_inputs or rec.get('dependencies') != expected_dependencies:
            return {'status': 'MISMATCH', 'code': 'ACTUAL_FILTER_OR_DEPENDENCY_MISMATCH'}
    if not static.get('all_requirements'):
        return {'status': 'UNKNOWN', 'code': 'MISSING_CHECKED_REQUIREMENTS'}
    for role in ('left', 'right'):
        target = static['operands'][role]
        rec = records[(target['step_id'], target['output_field'])]
        values[role], chosen[role] = rec['value'], rec
    left, right = chosen['left'], chosen['right']
    if any(left[k] != right[k] for k in ('source', 'measure', 'statistic', 'unit')):
        return {'status': 'MISMATCH', 'code': 'INCOMPATIBLE_OPERAND_SEMANTICS'}
    if left['snapshot_sha256'] != right['snapshot_sha256']:
        return {'status': 'MISMATCH', 'code': 'INCOMPATIBLE_SNAPSHOTS'}
    a, b = values['left'], values['right']
    if static['operation'] == 'SUBTRACT':
        value = a - b
        exact = {'kind': 'integer', 'value': value, 'unit': left['unit']}
    elif static['operation'] == 'DIVIDE':
        if b == 0:
            return {'status': 'UNDEFINED', 'code': 'ZERO_DENOMINATOR'}
        value = Fraction(a, b)
        exact = {'kind': 'rational', 'numerator': value.numerator, 'denominator': value.denominator, 'unit': 'dimensionless'}
    else:
        return {'status': 'UNKNOWN', 'code': 'UNRECOGNIZED_CALCULATION'}
    return {'status': 'PASS', 'code': 'VERIFIED_CALCULATION', 'result': exact,
            'derivation': {'operation': static['operation'], 'left': copy.deepcopy(static['operands']['left']),
                           'right': copy.deepcopy(static['operands']['right']), 'values': values,
                           'snapshot_sha256': copy.deepcopy(left['snapshot_sha256'])}}

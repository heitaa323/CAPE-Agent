"""Build the model inputs used to draft and check a plan."""
import copy
import json
from pathlib import Path

from . import extension, witness


PUBLIC_KEYS = {'anon_id', 'question', 'fragments', 'ir_fragments',
               'question_sha256', 'input_status', 'input_reject_reason'}


def public(row):
    if not isinstance(row, dict) or set(row) - PUBLIC_KEYS:
        raise ValueError('PREDICTION_INPUT_NOT_WHITELISTED')
    for key in ('anon_id', 'question'):
        if not isinstance(row.get(key), str) or not row[key]:
            raise ValueError('PUBLIC_TEXT_INVALID')
    for key in ('fragments', 'ir_fragments'):
        if not isinstance(row.get(key), list) or not all(isinstance(x, str) for x in row[key]):
            raise ValueError('PUBLIC_FRAGMENTS_INVALID')
    return {k: row[k] for k in ('anon_id', 'question', 'fragments', 'ir_fragments')}


def cat_prompt(row, prefix):
    r = public(row)
    assert '\nQUESTION:\n' not in prefix
    return (prefix + '\nQUESTION:\n' + r['question'] + '\n\nFRAGMENTS (public):\n'
            + json.dumps(r['ir_fragments'], ensure_ascii=False) + '\n\nOutput the IR JSON now.')


GUIDANCE = '''
DECISION RULES FOR THIS EXTRACTION
Treat the tools as a database interface. Copy unfamiliar equipment and country
labels from QUESTION. Their existence, uniqueness, or available rows is decided
by actual execution. Do not use world knowledge to reject a supplied label.
For a delivery query, "For COUNTRY, find/locate a delivery of EQUIPMENT" sets
COUNTRY as recipient unless QUESTION explicitly assigns a different role.
In a country/year UCDP fatality query, "best estimate" denotes SUM of best,
as defined in the public data statement. "Look up" describes data access and
does not require a tool literally named LOOKUP when the requested statistic is SUM.
accepts_reference is local to the parameter where it appears. A literal bound
on a SIPRI query does not forbid a later UCDP year from referring to its result.
Extract requirements, calculation, and answer first. Then list only unresolved
missing information that prevents a unique interpretation. Use at most three
short reasons, each at most 180 characters. Do not put deliberation, alternative
drafts, self-instructions, or claims about database contents into unknowns.
Compute status LAST: COMPLETE when the supported request is fully represented
and unknowns is empty; UNSURE when a required interpretation remains unresolved.
Keep unsupported operations explicit. Do not simplify MEAN, COUNT, monetary
value, absolute difference, percentages, or rounding into supported operations.
Ambiguous subtraction direction remains unresolved and requires UNSURE.
Emit exactly the requested JSON object, with status as its final field.
'''


def revise(original):
    payload = copy.deepcopy(original)
    messages = payload['messages']
    messages[-1]['content'] += '\n' + GUIDANCE
    schema = payload['response_format']['json_schema']['schema']
    properties = schema['properties']
    status = properties.pop('status')
    properties['unknowns'].update(maxItems=3)
    properties['unknowns']['items'].update(maxLength=180)
    properties['status'] = status
    schema['required'] = list(properties)
    return payload


def consistency_error(obj):
    if obj.get('status') == 'COMPLETE' and obj.get('unknowns'):
        return 'COMPLETE_WITH_UNRESOLVED_UNKNOWNS'
    if obj.get('status') == 'UNSURE' and not (obj.get('unknowns') or obj.get('unsupported')):
        return 'UNSURE_WITHOUT_REASON'
    return None

POLICY = "\n" + Path(__file__).with_name("public_capability_policy_v1.txt").read_text(encoding="utf-8")


def build_prompts(question: str) -> dict:
    """Return the plan prompt and the independent requirements prompt and schema."""
    row = {"anon_id": "question", "question": question, "fragments": [], "ir_fragments": []}
    request = {
        "messages": [{"role": "system", "content": POLICY + "\n" + witness.prompt(question, extension.registry())}],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "instance_witness", "strict": True,
                            "schema": witness.output_schema(question)},
        },
    }
    return {
        "plan_prompt": cat_prompt(row, extension.planner_prefix() + POLICY),
        "requirements_request": revise(request),
    }

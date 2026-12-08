"""Core planning and evidence verification for multi-source structured QA."""
from . import engine, evidence, extension, ucdp_audit, verifier
from .gate import gate_without_full_semantics
from .planning import build_prompts, consistency_error


def _preflight(question, plan, requirements, registry, compiler):
    return gate_without_full_semantics("coarse", question, plan, requirements, registry, compiler)


def execute_plan(question, plan, requirements, *, executor, scope, store, label="cape"):
    """Validate and execute parsed model outputs with the caller's backend."""
    error = consistency_error(requirements) if isinstance(requirements, dict) else None
    if error:
        return {"outcome": "TECHNICAL_FAILURE", "reason": error, "query_execution_started": False}
    return engine.execute(
        question, plan, requirements, extension.registry(), executor, scope, store,
        label, evidence, verifier, ucdp_audit, preflight=_preflight,
    )

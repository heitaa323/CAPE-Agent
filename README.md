# CAPE-Agent core implementation

Core implementation accompanying *CAPE-Agent: A Capability-Aware and Evidence-Constrained Agent for Multi-Source Structured Question Answering*. Use Python 3.10 or later from the repository root.

1. Call `cape_agent.build_prompts(question)` to obtain the plan prompt and the independent requirements request. Send them to an LLM and decode its two JSON responses.
2. Call `cape_agent.execute_plan(question, plan, requirements, executor=executor, scope=scope, store=store)` to run pre-query validation, execute the plan, and verify intermediate evidence. The result indicates whether a source query started and includes an answer when execution succeeds.

The model service and data backend are provided by the caller. The backend's `executor.V25` implements `validate`, `patched_compiler`, `compile_with`, and `execute` against the tool contracts in `cape_agent/base_registry.json`. Pass the source snapshot hashes as `scope["sipri_sha256"]` and `scope["ucdp_sha256"]`, and supply `store.sipri_path` and `store.ucdp_path` for independent evidence checks. The optional SIPRI spelling index can be built from the corresponding SIPRI snapshot with `python -m cape_agent.build_entity_index path/to/trade-register.csv`.

MSCQ questions, raw datasets, and evaluation scripts are outside this core-only distribution.

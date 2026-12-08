# CAPE-Agent

Core implementation for *CAPE-Agent: A Capability-Aware and Evidence-Constrained Agent for Multi-Source Structured Question Answering*. CAPE-Agent validates a typed plan before querying source data and verifies intermediate results before using them in a calculation.

## Quick start

Install with Python 3.10 or later and run the example from the repository root.

```sh
python -m pip install .
python examples/offline_demo.py
```

The example uses fictional CSV records and predefined model responses. It demonstrates a verified ratio, a stop before querying when a request asks for an unsupported operation, and a stop before calculation when a result is altered.

## Project layout

| Path | Purpose |
| --- | --- |
| `cape_agent/planning.py` | Prompts and schema for plan generation and task requirement extraction. |
| `cape_agent/gate.py`, `cape_agent/extension.py` | Pre-query checks, typed plan validation, and compilation interface. |
| `cape_agent/engine.py` | Execution flow from a candidate plan to an answer or stopping status. |
| `cape_agent/evidence.py`, `cape_agent/verifier.py` | Evidence records and checks on query conditions and result references. |
| `cape_agent/sipri_audit.py`, `cape_agent/ucdp_audit.py` | Independent verification against source CSV snapshots. |
| `examples/offline_demo.py` | Offline example with a small synthetic data backend. |

## Connect a model and data backend

1. Call `cape_agent.build_prompts(question)` to obtain the plan prompt and the independent requirements request. Send these to your model service and parse the two JSON responses.
2. Call `cape_agent.execute_plan(question, plan, requirements, executor=executor, scope=scope, store=store)`. The result reports the outcome, whether source querying started, and the answer when available.
3. Supply a backend with the `executor.V25` interface used by the execution engine. Its methods provide validation, compilation, and execution traces. Refer to the tool contracts in `cape_agent/base_registry.json` and the offline backend for the trace format. Supply `scope["sipri_sha256"]` and `scope["ucdp_sha256"]` for snapshot identification, and `store.sipri_path` and `store.ucdp_path` for independent source verification.

For SIPRI spelling normalization, generate the index from the corresponding SIPRI snapshot with `python -m cape_agent.build_entity_index path/to/trade-register.csv`. MSCQ questions, original source data, and benchmark evaluation scripts are distributed separately from this core project.

"""Run CAPE-Agent with predefined plans and fictional source records."""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from cape_agent import execute_plan
from cape_agent.extension import validate


COUNTRY = "Exampleland"
YEARS = (2017, 2016)
RECORDS = (
    ("example-1", COUNTRY, 2017, 7),
    ("example-2", COUNTRY, 2017, 5),
    ("example-3", COUNTRY, 2016, 8),
)
QUESTION = "What is the ratio of the total fatalities in Exampleland in 2017 to the total in 2016?"


def model_outputs(question, unsupported=()):
    """Return the two JSON objects normally supplied by the language model."""
    identifiers = ("later", "earlier")
    operand_refs = {
        side: {"ref_step": step_id, "ref_output": "fatality_total"}
        for side, step_id in zip(("left", "right"), identifiers)
    }
    queries = [
        {"id": step_id, "action": "ucdp.sum_fatalities", "arguments": {"country": COUNTRY, "year": year}}
        for step_id, year in zip(identifiers, YEARS)
    ]
    plan = {
        "ir_version": "typed-evidence-plan-v0.1",
        "question": question,
        "steps": queries + [{"id": "ratio", "action": "compute.divide", "arguments": operand_refs}],
        "answer": {"ref_step": "ratio", "ref_output": "result"},
    }
    requirements = {
        "status": "COMPLETE",
        "requirements": [
            {"id": step_id, "source": "UCDP", "operation": "SUM", "measure": "FATALITIES",
             "object": COUNTRY, "filters": {"year": year}}
            for step_id, year in zip(identifiers, YEARS)
        ],
        "calculation": {"operation": "DIVIDE", "left": "later", "right": "earlier"},
        "answer": {"parts": [{"calculation": True}]},
        "unsupported": list(unsupported),
        "unknowns": [],
    }
    return plan, requirements


class OfflineBackend:
    """Implement the executor interface for the example's two queries and capture step."""

    def __init__(self, snapshot_hashes, alter_result=False):
        self.snapshot_hashes = snapshot_hashes
        self.alter_result = alter_result

    @staticmethod
    def validate(plan, registry):
        return validate(plan, registry)

    def patched_compiler(self):
        return self.compile_plan

    @staticmethod
    def compile_with(compiler, plan, label, registry):
        return compiler(plan)

    @staticmethod
    def compile_plan(plan):
        queries = [
            {"step_id": step["id"], "source": "UCDP", "operation": "SUM_BEST_PROJECT",
             "constraints": step["arguments"],
             "project": {"sum_best_fatalities": f"{step['id']}:number"}}
            for step in plan["steps"][:-1]
        ]
        capture = plan["steps"][-1]
        inputs = [
            f"${value['ref_step']}" if isinstance(value, dict) else value
            for value in capture["arguments"]["items"]
        ]
        queries.append({"step_id": capture["id"], "source": "EXECUTOR", "operation": "CONCAT",
                        "inputs": inputs, "project": {"joined_text": "answer:str"}})
        return {"compiled": True, "plan": {"steps": queries}}

    def execute(self, compiled, label):
        steps = []
        bindings = {}
        for query in compiled["steps"][:-1]:
            conditions = query["constraints"]
            matching = [
                (event_id, best) for event_id, country, year, best in RECORDS
                if country == conditions["country"] and year == conditions["year"]
            ]
            step_id = query["step_id"]
            total = sum(best for _, best in matching)
            if self.alter_result and step_id == "later":
                total += 1
            bindings[step_id] = total
            steps.append({"step_id": step_id, "source": "UCDP", "operation": "SUM_BEST_PROJECT",
                          "resolved_inputs": conditions, "outputs": {step_id: total},
                          "record_locators": [event_id for event_id, _ in matching],
                          "cardinality_observed": len(matching)})
        capture = compiled["steps"][-1]
        parts = [bindings[item[1:]] if item.startswith("$") else item for item in capture["inputs"]]
        answer = "".join(map(str, parts))
        steps.append({"step_id": capture["step_id"], "source": "EXECUTOR", "operation": "CONCAT",
                      "resolved_inputs": {"args": parts}, "outputs": {"answer": answer}})
        return {"status": "PASS", "steps": steps, "actual_answer": answer,
                "snapshot_sha256": self.snapshot_hashes}


def main():
    with TemporaryDirectory(prefix="cape-agent-demo-") as directory:
        csv_path = Path(directory) / "fictional-events.csv"
        rows = "\n".join(",".join(map(str, row)) for row in RECORDS)
        csv_path.write_text(f"id,country,year,best\n{rows}\n", encoding="utf-8")
        digest = sha256(csv_path.read_bytes()).hexdigest()
        snapshot_hashes = {"sipri": None, "ucdp": digest}
        scope = {"sipri_sha256": None, "ucdp_sha256": digest}
        store = SimpleNamespace(sipri_path=None, ucdp_path=csv_path)
        cases = (
            ("verified ratio", QUESTION, (), False),
            ("unsupported operation", QUESTION.replace("ratio", "percentage"), ("percentage",), False),
            ("altered intermediate result", QUESTION, (), True),
        )
        for case, question, unsupported, altered in cases:
            plan, requirements = model_outputs(question, unsupported)
            executor = SimpleNamespace(V25=OfflineBackend(snapshot_hashes, alter_result=altered))
            result = execute_plan(question, plan, requirements, executor=executor, scope=scope, store=store)
            print(json.dumps({
                "case": case,
                "outcome": result["outcome"],
                "query_started": result["query_execution_started"],
                "answer": result.get("answer"),
            }))


if __name__ == "__main__":
    main()

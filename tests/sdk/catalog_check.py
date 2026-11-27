"""Check scenario ownership and the signed-operation vectors against the pinned contract."""
import copy
import hashlib
import json

from runner.task_coverage import read_recipes, recipe_call_count
from sdk.paths import ROOT, TRANSIT
from sdk.sdk_scenarios import CATALOG


def validate(scenarios):
    tasks = {owner: read_recipes(owner) for owner in (ROOT, TRANSIT)}
    identifiers = set()
    for case in scenarios:
        assert case["id"] not in identifiers, case["id"]
        identifiers.add(case["id"])
        assert case["steps"] and case["expected"] and case["proofs"], case["id"]
        for proof in case["proofs"]:
            task = proof["task"]
            assert task in tasks[ROOT if task.startswith("bindings::") else TRANSIT], proof
            source = proof["source"]
            owner = ROOT if source.startswith(("sdks/", "tests/sdk/")) else TRANSIT
            assert proof["anchor"] in (owner / source).read_text(), proof
    return len(identifiers)


if __name__ == "__main__":
    count = validate(CATALOG["scenarios"])
    schema = json.loads((TRANSIT / "contracts/transit-v1.schema.json").read_text())
    recipes = read_recipes(ROOT)
    for language in ("python", "node", "rust", "ruby", "c", "java", "dotnet", "beam"):
        parent = "bindings::python-test" if language == "python" else f"bindings::{language}-sdk-test"
        child = f"bindings::direct-catalog-{language}"
        assert recipe_call_count(parent, child, recipes[parent]) == 1, (parent, child)
    broken = copy.deepcopy(CATALOG["scenarios"])
    broken[0]["proofs"][0]["anchor"] = "missing SDK scenario implementation"
    try:
        validate(broken)
    except AssertionError:
        pass
    else:
        raise AssertionError("missing SDK scenario passed verification")
    vectors = json.loads((ROOT / "tests/sdk/sdk-operations-v1.json").read_text())
    for case in vectors["cases"]:
        wire = case["canonical"]
        document = json.loads(wire)
        assert document["definition"] == schema["x-transit"]["definition"], case["name"]
        assert json.dumps(document, separators=(",", ":")) == wire, case["name"]
        assert hashlib.sha256((case["domain"] + wire).encode()).hexdigest() == case["sha256"], case["name"]
    print(f"Verified proof owners for {count} SDK scenarios and {len(vectors['cases'])} signed-operation vectors.")

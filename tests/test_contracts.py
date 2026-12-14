from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

from jsonschema import Draft202012Validator
from pydantic import TypeAdapter, ValidationError
import pytest

from code_harness.contracts import (
    BatchSummary, EvalSummary, EvolutionHistory, Payload, PendingRun, TraceRecord,
)

ROOT = Path(__file__).resolve().parents[1]
PREVIEW = ROOT / "fixtures/contract_preview"
SCHEMA = json.loads((ROOT / "contracts/schemas.json").read_text())
VALIDATOR = Draft202012Validator(SCHEMA)
MODELS = {"summary.json": EvalSummary, "traces.jsonl": TraceRecord,
          "evolution.json": EvolutionHistory, "batch.json": BatchSummary}
PENDING = {"status": "PENDING_RUN", "mode": "real", "is_contract_preview": False, "data": None}


def records(name):
    text = (PREVIEW / name).read_text()
    return [json.loads(line) for line in text.splitlines()] if name.endswith(".jsonl") else [json.loads(text)]


def identifiers(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key.endswith("_id") or key == "id":
                yield value, key
            yield from identifiers(item)
    if isinstance(value, list):
        for item in value:
            yield from identifiers(item)


def reject(record):
    assert not VALIDATOR.is_valid(record)
    with pytest.raises(ValidationError):
        TypeAdapter(Payload).validate_python(record)


def test_schema_and_bindings():
    Draft202012Validator.check_schema(SCHEMA)
    assert set(p.name for p in PREVIEW.iterdir()) == set(MODELS)
    for definition in SCHEMA["$defs"].values():
        for field in definition["properties"].values():
            assert field["description"].startswith("Stage 2 ")
    subprocess.run([sys.executable, ROOT / "scripts/generate_contracts.py", "--check"], check=True)


@pytest.mark.parametrize("name", MODELS)
def test_preview(name):
    items = records(name)
    assert items
    for item in items:
        assert item["mode"] == "preview" and item["is_contract_preview"] is True
        VALIDATOR.validate(item)
        assert MODELS[name].model_validate(item).model_dump() == item
        assert isinstance(TypeAdapter(Payload).validate_python(item), MODELS[name])
        for obj, key in identifiers(item):
            assert obj[key].startswith("FIXTURE_")
            original = obj[key]
            obj[key] = "unmarked"
            reject(item)
            obj[key] = original


@pytest.mark.parametrize("name", MODELS)
def test_no_cross_mode_leaks(name):
    preview = records(name)[0]
    reject(dict(preview, is_contract_preview=False))
    real = dict(deepcopy(preview), is_contract_preview=False, mode="real")
    reject(real)
    for obj, key in identifiers(real):
        obj[key] = obj[key].removeprefix("FIXTURE_")
    VALIDATOR.validate(real)
    assert MODELS[name].model_validate(real).model_dump() == real


def test_pending_run():
    VALIDATOR.validate(PENDING)
    assert PendingRun.model_validate(PENDING).model_dump() == PENDING
    reject(dict(PENDING, data={}))
    reject(dict(PENDING, mode="preview", is_contract_preview=True))


def test_trace_and_story_links():
    traces = records("traces.jsonl")
    stories = records("evolution.json")[0]["cases"]
    assert len(stories) == 3
    assert {s["trace_id"] for s in stories} <= {t["trace_id"] for t in traces if not t["passed"]}
    for trace in traces:
        graph = trace["graph"]
        nodes = {n["node_id"] for n in graph["nodes"]}
        for edge in graph["edges"]:
            assert {edge["source_id"], edge["target_id"]} <= nodes
    reject(dict(traces[0], sample_score=1.01))
    reject(dict(traces[0], executor="unknown"))


def test_summary_shape_and_references():
    summary = records("summary.json")[0]
    batch = records("batch.json")[0]
    assert {g["repo_id"] for g in summary["groups"]} <= {r["repo_id"] for r in batch["repos"]}
    for group in summary["groups"]:
        for key in ("B0", "B2", "B3"):
            assert group[key]["repeats"] == 3
        for key in ("B1", "B2", "B3"):
            counts = group[key]["paired"]
            assert sum(counts[k] for k in ("win", "tie", "loss")) > 0
    wrong_repeats = deepcopy(summary)
    wrong_repeats["groups"][0]["B2"]["repeats"] = 1
    reject(wrong_repeats)
    missing_pair = deepcopy(summary)
    del missing_pair["groups"][0]["B3"]["paired"]
    reject(missing_pair)
    del summary["groups"][0]["B0"]
    reject(summary)

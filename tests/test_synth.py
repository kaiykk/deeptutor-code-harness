"""Only local synthetic repositories. No Phase 1 datasets."""

import json
from collections import Counter
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from code_harness.batch.manifest import Manifest, RepoSpec
from code_harness.batch.runner import Steps, run_batch
from code_harness.synth import (
    InsufficientEvidence,
    python_graph,
    synthesize,
    validate_tasks,
)

REPO = RepoSpec(
    repo_id="org/demo",
    git_url="https://github.com/org/demo.git",
    commit_sha="f" * 40,
    split="batch_scale",
    primary_languages=["Python"],
    size_tier="medium",
    domain="test",
    timeout_sec=30,
    max_cost_usd=0,
    target_questions=10,
)
FILES = {
    "pkg/api.py": "from .service import process as run\n\ndef entry():\n    return run()\n",
    "pkg/service.py": "from .storage import read, write\n\ndef process():\n    return write(read())\n",
    "pkg/storage.py": "def read(): return 123\n\ndef write(value):\n    return value\n",
    "pkg/dirty.py": "def invalid(\n",
    "README.md": "See misprocess here.\nUse `process` to read and write.",
    "notes.txt": "notes",
}


def test_ten_tasks_deterministic_evidence_and_rejection():
    tasks = synthesize(REPO, FILES)
    assert tasks == synthesize(REPO, dict(reversed(list(FILES.items()))))
    assert Counter(t.category for t in tasks) == {"C1": 3, "C2": 4, "C3": 1, "C4": 2}
    assert len(set(t.id for t in tasks)) == len(set(t.query for t in tasks)) == 10
    assert all(
        t.split == "batch_scale" and t.source == "ast_synth" and t.phase == "phase2_scale"
        for t in tasks
    )
    assert any(len(t.gold_evidence) == 3 for t in tasks[3:7])
    for task in tasks:
        if task.category == "C4":
            assert task.should_abstain and not task.gold_evidence
            assert all(task.symbol not in text for text in FILES.values())
        else:
            assert not task.should_abstain
            for ev in task.gold_evidence:
                lines = FILES[ev.file_path].splitlines()
                assert ev.symbol in lines[ev.start_line - 1]
                assert ev.start_line <= ev.end_line <= len(lines)
        if task.category == "C2":
            names = [e.symbol for e in task.gold_evidence]
            assert set(zip(names, names[1:])) <= {
                ("entry", "process"),
                ("process", "read"),
                ("process", "write"),
            }
    doc, source = tasks[7].gold_evidence
    assert (
        doc.file_path,
        doc.start_line,
        source.file_path,
        source.start_line,
        source.end_line,
    ) == ("README.md", 2, "pkg/service.py", 3, 4)
    validate_tasks([t.model_dump() for t in tasks], REPO, FILES)
    with pytest.raises(ValueError, match="batch_scale"):
        synthesize(REPO.model_copy(update={"split": "dev"}), FILES)


def test_graph_dict_and_negative_collision():
    graph = python_graph(FILES).model_dump()
    tasks = synthesize(REPO, FILES, graph)
    assert tasks == synthesize(REPO, FILES)
    collision = {**FILES, "notes.txt": tasks[-1].symbol}
    with pytest.raises(ValueError):
        validate_tasks(tasks, REPO, collision, graph)
    assert synthesize(REPO, collision, graph)[-1].symbol != tasks[-1].symbol
    graph["edges"].clear()
    with pytest.raises(ValueError):
        validate_tasks(tasks, REPO, FILES, graph)


@pytest.mark.parametrize(
    "damage", ["tag", "span", "chain", "abstain", "doc", "pin", "answer", "duplicate"]
)
def test_self_validator_rejects_tampering(damage):
    raw = [t.model_dump() for t in synthesize(REPO, FILES)]
    if damage == "tag":
        raw[0]["source"] = "golden"
    if damage == "span":
        raw[1]["gold_evidence"][0]["start_line"] += 1
    if damage == "chain":
        raw[3]["gold_evidence"].reverse()
    if damage == "abstain":
        raw[8]["should_abstain"] = False
    if damage == "doc":
        raw[7]["gold_evidence"][0].update(start_line=1, end_line=1)
    if damage == "pin":
        raw[2]["commit_sha"] = "e" * 40
    if damage == "answer":
        raw[5]["reference_answer"] = "inconsistent answer"
    if damage == "duplicate":
        raw[-1] = raw[-2]
    with pytest.raises(ValueError):
        validate_tasks(raw, REPO, FILES)


def test_shortage_and_shadowing():
    files = {**FILES, "README.md": "No documented symbol"}
    with pytest.raises(InsufficientEvidence, match="documented"):
        synthesize(REPO, files)
    files = {
        **FILES,
        "pkg/api.py": "from .service import process\ndef entry(process): return process()",
    }
    with pytest.raises(InsufficientEvidence, match="paths"):
        synthesize(REPO, files)
    files = {**FILES, "pkg/service.py": "def process(): return 1"}
    with pytest.raises(InsufficientEvidence):
        synthesize(REPO, files)


def test_stage2a_typescript_graph():
    files = {
        "README.md": "call entry",
        "app.ts": "export function entry(){return serve()}",
        "service.ts": "export function serve(){return write(read())}",
        "store.ts": "export function read(){return 0}\nexport function write(v){return v}",
    }
    graph = {
        "nodes": [
            dict(node_id=name, symbol=name, file_path=path, start_line=line, end_line=line)
            for name, path, line in [
                ("entry", "app.ts", 1),
                ("serve", "service.ts", 1),
                ("read", "store.ts", 1),
                ("write", "store.ts", 2),
            ]
        ],
        "edges": [
            dict(source_id=a, target_id=b, kind="DIRECT_CALLS", confidence=1.0)
            for a, b in [("entry", "serve"), ("serve", "read"), ("serve", "write")]
        ],
    }
    tasks = synthesize(REPO, files, graph)
    validate_tasks(tasks, REPO, files, graph)
    graph["edges"][0]["confidence"] = 0.6
    with pytest.raises(InsufficientEvidence):
        synthesize(REPO, files, graph)


def test_scale_pipeline_and_contract(tmp_path):
    def clone(ctx):
        ctx.checkout.mkdir()
        for path, text in FILES.items():
            dest = ctx.checkout / path
            dest.parent.mkdir(exist_ok=True)
            dest.write_text(text)

    m = Manifest(repos=[REPO], max_cost_usd=0, timeout_sec=30)
    result = run_batch(m, tmp_path, steps=Steps(clone_fn=clone))
    assert result.run_id.startswith("phase2_scale-")
    assert result.counts.DONE == 1 and result.budget_used_usd == 0
    tasks = json.loads(next(tmp_path.rglob("phase2_scale.json")).read_text())
    validate_tasks(tasks, REPO, FILES)
    schema = json.loads(
        (Path(__file__).resolve().parents[1] / "contracts/schemas.json").read_text()
    )
    Draft202012Validator(schema).validate(json.loads((tmp_path / "reports/batch.json").read_text()))


def test_stale_external_graph_cannot_certify_changed_code():
    graph = python_graph(FILES).model_dump()
    tasks = synthesize(REPO, FILES, graph)
    stale = {**FILES, "pkg/service.py": FILES["pkg/service.py"].replace("write(read())", "None")}
    with pytest.raises(ValueError, match="stale call"):
        validate_tasks(tasks, REPO, stale, graph)

"""Dataset audit is separate from proposal generation."""

from collections import Counter
from hashlib import sha256
import json

import pytest

from eval_suite.datasets import validate_dataset as ds


@pytest.mark.parametrize("split", ["dev", "holdout"])
def test_locked_questions(split):
    path = ds.HERE / f"phase1a_{split}.jsonl"
    manifest = json.loads((ds.HERE / "checksums.json").read_text())
    assert sha256(path.read_bytes()).hexdigest() == manifest[path.name]
    items = ds._load(split)
    assert len(items) == 15 == len({q.id for q in items})
    assert Counter(q.kind for q in items) == dict(C1=4, C2=5, C3=3, C4=3)
    for q in items:
        assert q.split == split and q.commit_sha == ds.PINS[split]["commit_sha"]
        assert q.repo_id == ds.PINS[split]["repo_id"]
        assert q.source == "independent_real_docs_code" and q.source != "ast_synth"
        assert q.required_key_points and q.reference_answer and q.query
        if q.should_abstain:
            assert q.kind == "C4" and not q.gold_evidence and q.negative_symbol in q.query
        else:
            assert q.gold_evidence
            assert all(e.symbol and 1 <= e.start_line <= e.end_line for e in q.gold_evidence)


def test_pinned_source_audit(tmp_path, capsys):
    ds.validate()
    log = capsys.readouterr().out
    assert log.count("15/15") == 2
    assert log.count("verified") == sum(
        (ds.CLONES / p["repo_id"].split("/")[-1]).exists() for p in ds.PINS.values()
    )
    ds.validate(tmp_path)
    assert capsys.readouterr().out.count("SKIPPED") == 2


def test_reject_drift_or_ast(tmp_path, monkeypatch):
    q = ds.load_dev()[0]
    for bad in (
        dict(source="ast_synth"),
        dict(commit_sha="0" * 40),
        dict(split="holdout"),
        dict(gold_evidence=[]),
        dict(expected_route="OUT_OF_SCOPE"),
        dict(should_abstain=True),
    ):
        with pytest.raises(ValueError):
            ds.Question.model_validate(q.model_dump() | bad)
    (tmp_path / "checksums.json").write_bytes((ds.HERE / "checksums.json").read_bytes())
    (tmp_path / "phase1a_dev.jsonl").write_text("changed")
    monkeypatch.setattr(ds, "HERE", tmp_path)
    with pytest.raises(ValueError, match="checksum"):
        ds.load_dev()


def test_evidence_tolerance_and_grep_errors(tmp_path, monkeypatch):
    q, *_, trap = ds.load_dev()
    span = ds.Evidence(file_path="example.py", start_line=6, end_line=6, symbol="found")
    sample = q.model_copy(update={"gold_evidence": [span]})
    outputs = iter(
        [
            q.commit_sha,
            b"found\n" + b"body\n" * 6,
            q.commit_sha,
            b"found\n" + b"body\n" * 6,
            q.commit_sha,
            b"found\n",
            q.commit_sha,
            q.commit_sha,
        ]
    )
    monkeypatch.setattr(ds.subprocess, "check_output", lambda *a, **k: next(outputs))
    ds.verify_source(tmp_path, sample)
    span.start_line = span.end_line = 7
    with pytest.raises(ValueError, match="invalid lines"):
        ds.verify_source(tmp_path, sample)
    with pytest.raises(ValueError, match="invalid lines"):
        ds.verify_source(tmp_path, sample)
    for status in (0, 2):
        monkeypatch.setattr(ds.subprocess, "run", lambda *a, **k: ds.subprocess.CompletedProcess(a, status))
        with pytest.raises(ValueError, match="negative search"):
            ds.verify_source(tmp_path, trap)

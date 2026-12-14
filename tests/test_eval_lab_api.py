"""Exercise the mounted routes against the actual DeepTutor auth dependencies."""

import json
from pathlib import Path
import os
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest

from adapters.deeptutor import eval_lab as lab

BASE = "/api/code-harness/eval-lab"
FILES = ("summary.json", "traces.jsonl", "evolution.json", "batch.json")


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    home = tmp_path_factory.mktemp("deeptutor")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("HOME", str(home))
        patch.setenv("DEEPTUTOR_HOME", str(home))
        patch.syspath_prepend(str(lab.ROOT / "upstream/deeptutor"))
        from adapters.deeptutor.app import app
        from deeptutor.api.routers import auth

        patch.setattr(auth, "AUTH_ENABLED", False)
        yield TestClient(app)


@pytest.fixture(autouse=True)
def reports(tmp_path, monkeypatch):
    monkeypatch.setattr(lab, "REPORTS", tmp_path)
    return tmp_path


def test_cold_start(tmp_path):
    script = """
import sys
from adapters.deeptutor.app import app
forbidden = {"tree_sitter", "fastembed", "ragas", "deepeval"}
assert not forbidden.intersection(sys.modules), forbidden.intersection(sys.modules)
"""
    subprocess.run(
        [sys.executable, "-c", script],
        check=True,
        cwd=lab.ROOT,
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(tmp_path),
            "DEEPTUTOR_HOME": str(tmp_path),
            "PYTHONPATH": str(lab.ROOT / "upstream/deeptutor"),
        },
    )


def test_health_and_auth(client, monkeypatch):
    from deeptutor.api.routers import auth

    assert client.get(BASE + "/health").json() == {"status": "ok"}
    monkeypatch.setattr(auth, "AUTH_ENABLED", True)
    for name in ("health", "summary", "traces", "batch", "evolution"):
        assert client.get(f"{BASE}/{name}?mode=preview").status_code == 401


def test_policy(client, monkeypatch):
    from deeptutor.multi_user import learning_access

    monkeypatch.setattr(
        learning_access,
        "current_learning_policy",
        lambda: {"allowed_surfaces": ["chat"]},
    )
    assert client.get(BASE + "/summary").status_code == 403


def check_headers(response, mode):
    assert response.headers["X-CodeTutor-Data-Mode"] == mode
    assert response.headers.get("X-CodeTutor-Contract-Preview") == (
        "true" if mode == "preview" else None
    )
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("filename", FILES)
def test_sources(client, reports, filename):
    url = BASE + "/" + Path(filename).stem
    for suffix in ("", "?mode=real"):
        response = client.get(url + suffix)
        assert response.status_code == 200
        check_headers(response, "real")
        assert response.json() == {
            "status": "PENDING_RUN",
            "mode": "real",
            "is_contract_preview": False,
            "data": None,
        }
        assert "FIXTURE_" not in response.text

    raw = (lab.PREVIEW / filename).read_text()
    response = client.get(url + "?mode=preview")
    assert response.status_code == 200
    check_headers(response, "preview")
    traces = filename.endswith(".jsonl")
    expected = (
        [json.loads(line) for line in raw.splitlines()] if traces else json.loads(raw)
    )
    assert response.json() == expected

    path = reports / filename
    for invalid in (
        raw,
        "invalid",
        raw.replace('"preview"', '"real"').replace(
            '"is_contract_preview": true', '"is_contract_preview": false'
        ),
    ):
        path.write_text(invalid)
        response = client.get(url)
        assert response.status_code == 500
        assert "FIXTURE_" not in response.text

    # Only test-local copies, outside reports/.
    valid = (
        raw.replace('"preview"', '"real"')
        .replace('"is_contract_preview": true', '"is_contract_preview": false')
        .replace("FIXTURE_", "")
    )
    path.write_text(valid)
    response = client.get(url)
    check_headers(response, "real")
    assert response.status_code == 200
    assert "FIXTURE_" not in response.text
    assert response.json() == (
        [json.loads(line) for line in valid.splitlines()]
        if traces
        else json.loads(valid)
    )
    if traces:
        path.write_text("")
        assert client.get(url).json() == []
        path.write_text(valid.replace('"dev"', '"holdout"'))
        assert client.get(url).json() == []
        assert client.get(url + "?split=holdout").json() == []


def test_summary_filters(client):
    url = BASE + "/summary?mode=preview"
    for key in ("split=holdout", "repo_id=FIXTURE_CEDAR"):
        groups = client.get(url + "&" + key + "&category=C3").json()["groups"]
        assert len(groups) == 1
        assert groups[0]["category"] == "C3"
        assert groups[0]["split"] == "holdout"
        assert groups[0]["repo_id"] == "FIXTURE_CEDAR"
    empty = client.get(url + "&repo_id=FIXTURE_OAK")
    assert empty.status_code == 204 and not empty.content
    check_headers(empty, "preview")


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ("category=C2", [1, 5]),
        ("passed=false", [1, 2, 3]),
        ("route_type=OUT_OF_SCOPE", [4]),
        ("executor=codex_cli", []),
        ("repo_id=FIXTURE_OAK", []),
        ("split=holdout", []),
        (
            "repo_id=FIXTURE_MAPLE&category=C2&split=dev&route_type=DEEP_MULTI_HOP&executor=deepseek_api&passed=true",
            [5],
        ),
    ],
)
def test_trace_filters(client, filters, expected):
    result = client.get(BASE + "/traces?mode=preview&" + filters)
    assert [t["trace_id"] for t in result.json()] == [
        f"FIXTURE_TRACE_{i}" for i in expected
    ]


def test_batch_filters(client):
    url = BASE + "/batch?mode=preview"
    batch = client.get(url + "&status=DONE&q=CeDaR").json()
    assert [r["repo_id"] for r in batch["repos"]] == ["FIXTURE_CEDAR"]
    assert client.get(url + "&status=DONE&q=oak").json()["repos"] == []
    assert batch["counts"] == client.get(url).json()["counts"]


def test_read_only(client):
    assert client.post(BASE + "/summary").status_code == 405
    for query in (
        "summary?mode=other",
        "batch?status=BAD",
        "traces?executor=unknown",
        "summary?category=C5",
    ):
        assert client.get(BASE + "/" + query).status_code == 422

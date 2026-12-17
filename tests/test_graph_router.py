"""Offline multi-language integration tests. No model downloads or live completions."""

import hashlib
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from code_harness.contracts import TraceRecord, Usage
from code_harness.embeddings import BgeM3Embedder, HashEmbedder
from code_harness.executor import (
    EXECUTORS,
    DeepSeekApiExecutor,
    ExecutionResult,
    Pricing,
    QueryExecutor,
    RawCitation,
)
from code_harness.graph import build_index, load_index, namespace, parser
from code_harness.router import (
    HarnessPolicy,
    append_trace,
    classify_query,
    grep_symbol,
    read_file_range,
    retrieve,
    run_query,
)
from code_harness.verifier import verify_citation

SHA = "a" * 40
REPO = "team/tools"
ROOT = Path(__file__).resolve().parents[1]
SCHEMA = Draft202012Validator(json.loads((ROOT / "contracts/schemas.json").read_text()))
FILES = {
    "app.py": """from lib import Base
import lib as backend
class Handler(Base):
    def start(self):
        return launch()

def launch():
    backend.dispatch()
    bus.emit("tasks.ready")
    bus.emit("data")
""",
    "lib.py": """class Base:
    pass

def dispatch():
    return 7
""",
    "other.py": """def dispatch():
    return 8
""",
    "client.py": """from service import Worker
def consume():
    worker = Worker()
    worker.dispatch()
""",
    "service.py": "class Worker:\n    def dispatch(self):\n        return 9\n",
    "plugin.ts": """import * as svc from './src/service'
export function subscribe() {
    bus.on("tasks.ready", svc.boot)
    svc.boot()
}
""",
    "src/service.ts": """export interface Plugin { run(): void }
export function boot() {
    return true
}
""",
    "dup.ts": "export function boot() { return false }\n",
    "server.js": """export function server() {
    bus.on("data", cb)
    bus.emit("ok")
}
""",
    "http.go": "package http\nfunc Serve() int { return 1 }\n",
    "queue.rs": "pub fn enqueue() -> bool { true }\n",
    "settings.yaml": "max_retries: 10\n",
    "broken.py": "def malformed(:\n    return missing(\n",
    "README.md": "# Getting started\nCall launch to start.\n## API\nsubscribe handles tasks.ready.\n",
}


def populate(root, files):
    root.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


@pytest.fixture
def repo(tmp_path):
    return populate(tmp_path / "source", FILES)


@pytest.fixture
def index(tmp_path, repo):
    return build_index(repo, REPO, SHA, tmp_path / "indices", embedder=HashEmbedder())


def links(index, kind):
    g = index.graph
    return [
        (g.nodes[e.source_id], g.nodes[e.target_id], e.confidence)
        for e in g.edges
        if e.kind == kind
    ]


def test_structure_and_resolution(index):
    graph = index.graph
    assert set(graph.kinds.values()) == {
        "File",
        "Module",
        "Class",
        "Interface",
        "Function",
        "ConfigKey",
        "DocSection",
    }
    assert graph.parse_degraded["broken.py"]
    for node in graph.nodes.values():
        assert 1 <= node.start_line <= node.end_line <= len(FILES[node.file_path].splitlines())
    symbols = {n.symbol for n in graph.nodes.values()}
    assert {
        "Handler",
        "subscribe",
        "Serve",
        "enqueue",
        "server",
        "Plugin",
        "max_retries",
    } <= symbols
    assert any(a.symbol == "Handler" and b.symbol == "start" for a, b, _ in links(index, "DEFINES"))
    assert any(a.symbol == "Handler" and b.symbol == "Base" for a, b, _ in links(index, "INHERITS"))
    assert any(
        a.file_path == "plugin.ts" and b.file_path == "src/service.ts"
        for a, b, _ in links(index, "IMPORTS")
    )
    assert any(b.symbol == "subscribe" for _, b, _ in links(index, "EXPORTS"))
    assert any(
        a.symbol == "Getting started" and b.symbol == "launch"
        for a, b, _ in links(index, "DOC_MENTIONS")
    )
    calls = links(index, "DIRECT_CALLS")
    assert any(a.symbol == "start" and b.symbol == "launch" and w == 1 for a, b, w in calls)
    for src, symbol, path in [
        ("launch", "dispatch", "lib.py"),
        ("consume", "dispatch", "service.py"),
        ("subscribe", "boot", "src/service.ts"),
    ]:
        assert [
            (b.file_path, w) for a, b, w in calls if a.symbol == src and b.symbol == symbol
        ] == [(path, 0.75)]
    [(a, b, w)] = links(index, "REGISTRY_EVENT_LINK")
    assert {a.symbol, b.symbol} == {"subscribe", "launch"} and 0.6 <= w <= 0.8
    for edge in graph.edges:
        assert edge.confidence == 1 or 0.6 <= edge.confidence <= 0.8


def test_grammar_absent(monkeypatch, repo, tmp_path):
    def missing(language):
        raise ImportError

    monkeypatch.setattr(parser, "_grammar", missing)
    idx = build_index(repo, REPO, SHA, tmp_path / "idx", embedder=HashEmbedder())
    assert idx.graph.parse_degraded["app.py"] and idx.graph.parse_degraded["plugin.ts"]
    test_structure_and_resolution(idx)
    assert idx.search("malformed")[0].node.file_path == "broken.py"


def test_same_stem_and_same_method_do_not_escape_import_scope(tmp_path):
    repo = populate(
        tmp_path / "mixed",
        {
            "api.py": "class First:\n    def save(self): pass\nclass Second:\n    def save(self): pass",
            "api.ts": "export function save() {}",
            "main.py": "from api import Second\ndef start():\n    writer = Second()\n    writer.save()",
        },
    )
    index = build_index(repo, REPO, SHA, tmp_path / "idx", embedder=HashEmbedder())
    assert {b.file_path for _, b, _ in links(index, "IMPORTS")} == {"api.py"}
    assert [
        (b.file_path, b.start_line)
        for _, b, _ in links(index, "DIRECT_CALLS")
        if b.symbol == "save"
    ] == [("api.py", 4)]


def test_cache_and_isolation(index, repo, tmp_path):
    class FailIfCalled(HashEmbedder):
        def embed(self, texts):
            pytest.fail("cache hit should not re-embed")

    other = populate(tmp_path / "second", {"alt.py": "def hidden_symbol(): return True\n"})
    folder = index.folder.parent
    hit = build_index(repo, REPO, SHA, folder, embedder=FailIfCalled())
    assert hit.graph == index.graph
    for name, sha in [("team_tools", SHA), (REPO, "b" * 40), ("team/other", "c" * 40)]:
        second = build_index(other, name, sha, folder, embedder=HashEmbedder())
        assert second.folder != hit.folder
        assert {n.file_path for n in second.graph.nodes.values()} == {"alt.py"}
        assert "launch" not in second.sparse.postings
        # Fallback also stores a contiguous lexical chunk of this file.
        assert len(second.sparse.chunks) == 1 + int(second.graph.parse_degraded["alt.py"])
        assert len(second.vectors) == 1 and second.dense_ids.tolist() == [0]
        assert all(
            second.graph.nodes[c.node_id].file_path == "alt.py" for c in second.sparse.chunks
        )
        assert all(h.node.file_path == "alt.py" for h in second.search("launch"))
    reloaded = load_index(folder, REPO, SHA, embedder=HashEmbedder())
    assert reloaded.search("launch") == index.search("launch")
    assert "hidden_symbol" not in reloaded.sparse.postings
    with pytest.raises(ValueError):
        load_index(folder, REPO, SHA)
    for bad in ("../outside", "/root", "x//y", "x\\y"):
        with pytest.raises(ValueError):
            namespace(bad, SHA)


def test_exclusions_and_tools(tmp_path):
    files = {
        f"{folder}/blocked.py": "def hidden(): pass"
        for folder in [
            ".gitignore-dir/node_modules",
            "build",
            "dist",
            "vendor",
            ".env.local",
            "config",
            ".cache",
        ]
    }
    files["big.py"] = "hidden" * 50000
    files["binary.py"] = "hidden\0"
    files[".env.py"] = "hidden"
    files["good.py"] = "def good():\n    return 3"
    src = populate(tmp_path / "safe", files)
    (src / "link.py").symlink_to(src / "good.py")
    (src / "linked").symlink_to(src)
    idx = build_index(src, REPO, SHA, tmp_path / "idx", embedder=HashEmbedder())
    assert set(idx.graph.pins) == {"good.py"}
    assert grep_symbol(src, "hidden") == []
    assert grep_symbol(src, ".*") == []
    assert grep_symbol(src, "good") == [("good.py", 1)]
    assert read_file_range(src, "good.py", 2, 2) == "    return 3"
    assert read_file_range(src, "good.py", 1, 90) == ""
    assert read_file_range(src, "linked/good.py", 1, 2) == ""
    assert read_file_range(src, "link.py", 1, 2) == ""
    assert read_file_range(src, "../safe/good.py", 1, 2) == ""


def claim(path="app.py", start=7, end=9, symbol="launch"):
    return RawCitation(file_path=path, start_line=start, end_line=end, symbol=symbol)


class MockExecutor(QueryExecutor):
    name = "deepseek_api"

    def __init__(self, citations=None):
        self.calls = []
        self.claims = [claim()] if citations is None else citations

    def execute(self, query, evidence, *, hints=""):
        self.calls.append((query, evidence, hints))
        return ExecutionResult(
            answer="launch calls dispatch",
            citations=self.claims,
            usage=[
                Usage(step="mock", prompt_tokens=12, completion_tokens=4, cost_usd=0, latency_ms=1)
            ],
        )


def validate(trace):
    SCHEMA.validate(trace.model_dump())
    assert TraceRecord.model_validate_json(trace.model_dump_json()) == trace


def test_fast_and_fixed_hybrid(index, repo, tmp_path):
    mock = MockExecutor()
    trace = run_query(index, repo, "Where is launch defined?", executor=mock)
    validate(trace)
    assert trace.route_type == "FAST_SINGLE_HOP" and not trace.escalated
    assert trace.citations[0].excerpt.startswith("def launch")
    assert len(mock.calls[0][1]) <= 3
    assert not any(u.step.startswith("L3") for u in trace.usage)
    trace_file = tmp_path / "traces.jsonl"
    append_trace(trace_file, trace)
    append_trace(trace_file, trace)
    assert len(trace_file.read_text().splitlines()) == 2
    with pytest.raises(ValueError):
        append_trace(trace_file, trace.model_copy(update={"split": "holdout"}))
    b1 = run_query(index, repo, "Trace launch", baseline="B1", executor=mock)
    assert b1.route_type == "FAST_SINGLE_HOP" and not b1.graph.nodes and not b1.escalated
    assert all(not h.exact for h in index.search("launch", exact=False))
    assert index.search("launch")[0].exact
    validate(b1)


def test_deep_and_policy(index, repo, tmp_path):
    policy_file = tmp_path / "policy.json"
    policy_file.write_text(
        json.dumps(
            dict(
                version="round-2",
                min_confidence=0.99,
                fast_k=1,
                max_tool_steps=2,
                sop_hints="cite source first",
            )
        )
    )
    policy = HarnessPolicy.load(policy_file)
    generated = MockExecutor()
    trace = run_query(
        index, repo, "locate launch", executor=generated, policy=policy, baseline="B3"
    )
    validate(trace)
    assert trace.escalated and trace.route_type == "DEEP_MULTI_HOP" and trace.citations
    assert generated.calls[0][-1] == "cite source first"
    assert any(e.kind == "REGISTRY_EVENT_LINK" for e in trace.graph.edges)
    assert {"launch", "subscribe", "boot", "Getting started"} <= {
        n.symbol for n in trace.graph.nodes
    }
    assert any("L2=" in u.step and "L2=0" not in u.step for u in trace.usage)
    steps = [u.step.split()[1] for u in trace.usage if u.step.startswith("L3")]
    assert steps == ["grep_symbol", "read_file_range"]
    deep = run_query(index, repo, "Trace the call chain from launch", executor=generated)
    assert deep.route_type == "DEEP_MULTI_HOP" and not deep.escalated
    assert len([u for u in deep.usage if u.step.startswith("L3")]) <= 3
    yaml_path = tmp_path / "policy.yaml"
    yaml_path.write_text("fast_k: 1\nmax_hops: 1\nevent_weight: 0\n")
    shallow = retrieve(index, repo, "Trace launch", policy=HarnessPolicy.load(yaml_path))
    assert "subscribe" not in {n.symbol for n in shallow.graph.nodes}
    for options in (
        {"max_hops": 4},
        {"max_tool_steps": 6},
        {"min_confidence": 1.1},
        {"unknown": True},
    ):
        with pytest.raises(ValidationError):
            HarnessPolicy(**options)


def test_conflict_audit(index, repo):
    query = "README vs code conflict for launch"
    assert classify_query(query).route_type == "CONFLICT_AUDIT"
    audit = run_query(
        index, repo, query, executor=MockExecutor([claim(), claim("README.md", 1, 2, "launch")])
    )
    assert audit.route_type == "CONFLICT_AUDIT" and len(audit.citations) == 2
    assert not run_query(index, repo, query, executor=MockExecutor()).citations
    validate(audit)


def test_dynamic_adds_an_unlinked_call_site(tmp_path):
    root = populate(
        tmp_path / "source",
        {
            "entry.py": "def launch(): pass",
            "unlinked.py": "getattr(module, 'launch')()",
        },
    )
    idx = build_index(root, REPO, SHA, tmp_path / "idx", embedder=HashEmbedder())

    def trace(budget):
        return retrieve(
            idx, root, "Trace launch", policy=HarnessPolicy(fast_k=1, max_tool_steps=budget)
        )

    assert {item.file_path for item in trace(0).evidence} == {"entry.py"}
    extra = trace(2)
    assert {item.file_path for item in extra.evidence} == {"entry.py", "unlinked.py"}
    assert extra.usage[-1].step.startswith("L3 read_file_range unlinked.py")
    assert extra.usage[-1].step.endswith("added=1")


def test_verification(repo, tmp_path):
    def check(c):
        return verify_citation(repo, REPO, SHA, c)

    valid = check(claim())
    assert valid.path_exists and valid.lines_valid and valid.symbol_hit
    assert valid.excerpt_hash == hashlib.sha256(valid.excerpt.encode()).hexdigest()
    (tmp_path / "escape.py").write_text("def launch(): pass")
    (repo / "escape.py").symlink_to(tmp_path / "escape.py")
    for path in (
        "fake.py",
        "../escape.py",
        "escape.py",
        str(repo / "app.py"),
        "a/../app.py",
        ".env.py",
    ):
        result = check(claim(path))
        assert not result.path_exists and not result.excerpt and not result.symbol_hit
    assert check(claim(start=0)) is None
    assert not check(claim(start=10, end=8)).lines_valid
    assert not check(claim(end=200)).lines_valid
    assert not check(claim(symbol="launc")).symbol_hit
    assert not check(claim(symbol="missing")).symbol_hit
    (repo / "buffer.py").write_text("needle\n" + "#\n" * 11 + "needle")
    assert check(claim("buffer.py", 6, 6, "needle")).symbol_hit
    assert check(claim("buffer.py", 8, 8, "needle")).symbol_hit
    assert not check(claim("buffer.py", 7, 7, "needle")).symbol_hit


@pytest.mark.parametrize(
    "query",
    [
        "Where is nonexistent feature?",
        "Find do_not_exist()",
        "Does launch support imaginary_transport?",
        "虚构的模块在哪",
        "teleportation",
        "Does launch support teleportation?",
        "launch 支持 teleportation 吗？",
    ],
)
def test_abstain(index, repo, query):
    mock = MockExecutor()
    trace = run_query(index, repo, query, executor=mock)
    assert not mock.calls and trace.answer.startswith("ABSTAIN") and not trace.citations
    assert trace.route_type == "OUT_OF_SCOPE" or trace.escalated
    validate(trace)


def test_unstructured_references_are_also_checked(index, repo):
    class InlineExecutor(MockExecutor):
        def execute(self, *args, **kwargs):
            result = super().execute(*args, **kwargs)
            result.answer = self.answer
            return result

    mock = InlineExecutor()
    mock.answer = "See app.py#L7-L8."
    assert run_query(index, repo, "launch", executor=mock).citations
    mock.answer = "See app.py:7 and madeup.py:400."
    trace = run_query(index, repo, "launch", executor=mock)
    assert not trace.citations and "madeup" not in trace.answer


def test_invalid_output_and_stale_tree(index, repo):
    for claims in ([claim(), claim("madeup.py")], [claim(symbol="wrong")], [], [claim(end=900)]):
        mock = MockExecutor(claims)
        trace = run_query(index, repo, "launch", executor=mock)
        assert len(mock.calls) == 1 and not trace.citations and trace.answer.startswith("ABSTAIN")
        assert any(u.step == "mock" for u in trace.usage)
        validate(trace)
    (repo / "app.py").write_text(FILES["app.py"] + "# changed")
    assert not run_query(index, repo, "launch", executor=MockExecutor()).citations


def test_empty_index(tmp_path):
    root = populate(tmp_path / "repo", {})
    idx = build_index(root, REPO, SHA, tmp_path / "idx", embedder=HashEmbedder())
    assert not idx.search("run")
    assert run_query(idx, root, "run").answer.startswith("ABSTAIN")


def test_git_pin_excludes_untracked_and_dirty_sources(tmp_path):
    repo = populate(tmp_path / "git", {"tracked.py": "def run(): pass"})

    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()

    git("init", "-q")
    git("add", "tracked.py")
    git(
        "-c",
        "user.name=kaiykk",
        "-c",
        "user.email=109161553+kaiykk@users.noreply.github.com",
        "commit",
        "--no-gpg-sign",
        "-qm",
        "Synthetic parser fixture",
    )
    sha = git("rev-parse", "HEAD")
    folder = tmp_path / "indices"
    with pytest.raises(ValueError, match="HEAD"):
        build_index(repo, REPO, SHA, folder, embedder=HashEmbedder())
    populate(repo, {"untracked.py": "def absent(): pass", "tracked.py": "def changed(): pass"})
    with pytest.raises(ValueError, match="blob"):
        build_index(repo, REPO, sha, folder, embedder=HashEmbedder())
    populate(repo, {"tracked.py": "def run(): pass"})
    idx = build_index(repo, REPO, sha, folder, embedder=HashEmbedder())
    assert set(idx.graph.pins) == {"tracked.py"}
    assert not run_query(idx, repo, "find absent()", executor=MockExecutor()).citations


def test_lazy_local_model(monkeypatch, tmp_path):
    from scripts import stage0_embedding

    loaded = []

    def load(name, path):
        loaded.append((name, path))
        return lambda texts: [[1.0, 2.0] for _ in texts]

    monkeypatch.setattr(stage0_embedding, "load", load)
    encoder = BgeM3Embedder(tmp_path)
    assert not loaded
    with pytest.raises(RuntimeError, match="BGE_M3_DIR"):
        encoder.embed(["query"])
    (tmp_path / "model.onnx").touch()
    assert encoder.embed(["query"]) == encoder.embed(["another"])
    assert loaded == [("BAAI/bge-m3", tmp_path)]


def test_provider_contract_and_billing():
    responses = [json.dumps(dict(answer="ok", citations=[claim().model_dump()])), "bad output"]

    def create(**params):
        assert params["model"] == "offline" and params["temperature"] == 0 and params["top_p"] == 1
        assert params["response_format"] == {"type": "json_object"}
        return SimpleNamespace(
            usage=SimpleNamespace(
                prompt_tokens=100, prompt_cache_hit_tokens=20, completion_tokens=5
            ),
            choices=[SimpleNamespace(message=SimpleNamespace(content=responses.pop(0)))],
        )

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    executor = DeepSeekApiExecutor(
        client=client,
        model="offline",
        pricing=Pricing(
            input_per_million="2.0", output_per_million="4.0", cached_input_per_million="0.5"
        ),
    )
    result = executor.execute("query", [])
    assert result.citations == [claim()] and result.answer == "ok"
    bill = result.usage[0]
    assert (bill.prompt_tokens, bill.completion_tokens, bill.cost_usd) == (100, 5, 0.00019)
    bad = executor.execute("query", [])
    assert not bad.citations and bad.usage[0].cost_usd == bill.cost_usd
    for name in ("codex_cli", "dsh"):
        with pytest.raises(NotImplementedError, match="Planned for Stage 4 v2 iteration"):
            EXECUTORS[name]().execute("query", [])


def test_query_api(monkeypatch, tmp_path):
    from adapters.deeptutor import query_api
    from code_harness import router

    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.syspath_prepend(str(ROOT / "upstream/deeptutor"))
    from deeptutor.api.routers import auth

    from adapters.deeptutor.app import app

    manifest = tmp_path / "repos.yaml"
    entries = [
        dict(repo_id=REPO, commit_sha=SHA, split="dev"),
        dict(repo_id="team/private", commit_sha=SHA, split="holdout"),
    ]
    manifest.write_text(json.dumps(dict(repos=entries)))
    monkeypatch.setattr(query_api, "MANIFEST", manifest)
    monkeypatch.setattr(query_api, "INDEX_DIR", tmp_path / "indices")
    monkeypatch.setattr(query_api, "REPOS", tmp_path / "sources")
    for entry in entries:
        name = entry["repo_id"]
        root = populate(query_api.REPOS / namespace(name, SHA), FILES)
        build_index(root, name, SHA, query_api.INDEX_DIR, embedder=HashEmbedder())
    monkeypatch.setattr(
        query_api, "_index", lambda *args: load_index(*args, embedder=HashEmbedder())
    )
    monkeypatch.setattr(router, "DeepSeekApiExecutor", MockExecutor)
    client = TestClient(app)
    url = "/api/code-harness"
    data = dict(repo_id=REPO, commit_sha=SHA, query="where is launch")
    monkeypatch.setattr(auth, "AUTH_ENABLED", True)
    assert client.get(url + "/indices").status_code == 401
    assert client.post(url + "/query", json=data).status_code == 401
    monkeypatch.setattr(auth, "AUTH_ENABLED", False)
    assert client.get(url + "/indices").json() == [dict(repo_id=REPO, commit_sha=SHA)]
    assert client.post(url + "/query", json=dict(data, repo_root="..")).status_code == 422
    assert client.post(url + "/query", json=dict(data, repo_id="team/private")).status_code == 404
    response = client.post(url + "/query", json=data)
    assert response.status_code == 200
    assert response.headers["X-CodeTutor-Evaluation"] == "PENDING_RUN"
    assert response.json()["citations"]
    SCHEMA.validate(response.json())


def test_sparse_only_slots_and_dense_scatter(tmp_path):
    import numpy as np

    files = {
        "settings.yaml": "retry_limit: 4\n",
        "tests/test_widget.py": "def fake_widget(): return 42\n",
        "worker.py": "def real_widget(): return 7\n",
        "window.py": "".join(f"# marker{i}\n" for i in range(1, 82)),
    }
    root = populate(tmp_path / "source", files)
    idx = build_index(root, REPO, SHA, tmp_path / "idx", embedder=HashEmbedder(), length_key=len)
    ids = set(idx.dense_ids.tolist())
    assert idx.vectors.shape == (len(ids), 256)
    assert len(ids) < len(idx.sparse.chunks)
    windows = {}
    for i, c in enumerate(idx.sparse.chunks):
        node = idx.graph.nodes[c.node_id]
        if node.file_path == "window.py":
            windows[c.start_line] = i in ids
        if idx.graph.kinds[c.node_id] == "ConfigKey" or node.file_path.startswith("tests/"):
            assert i not in ids
    assert windows == {1: True, 41: False, 81: True}
    for query in ("fake_widget", "retry_limit"):
        hit = idx.search(query)[0]
        assert hit.exact and hit.bm25 > 0 and hit.cosine == 0.0
    assert idx.search("real_widget")[0].cosine > 0
    original = idx.dense_ids.copy()
    for invalid in (original[:-1], original[::-1], original.astype(float), original + 100):
        np.save(idx.folder / "dense_ids.npy", invalid)
        with pytest.raises(ValueError, match="Incomplete"):
            load_index(tmp_path / "idx", REPO, SHA, embedder=HashEmbedder())


def test_all_sparse_and_wrong_metadata(tmp_path):
    class NoEncoder(HashEmbedder):
        def embed(self, texts):
            pytest.fail("no vectors expected")

    root = populate(tmp_path / "source", {"test_x.py": "def probe(): return True\n"})
    idx = build_index(root, REPO, SHA, tmp_path / "idx", embedder=NoEncoder())
    assert idx.vectors.shape == (0, 256)
    assert idx.search("probe")[0].exact
    path = idx.folder / "meta.json"
    meta = json.loads(path.read_text())
    assert meta["version"] == 2 and meta["dim"] == 256
    for change in (dict(version=1), dict(dim=384), dict(model="other")):
        path.write_text(json.dumps(meta | change))
        with pytest.raises(ValueError, match="mismatch"):
            load_index(tmp_path / "idx", REPO, SHA, embedder=NoEncoder())


def test_multilingual_default_local_only(tmp_path, monkeypatch):
    from code_harness.embeddings import LocalMultilingualEmbedder
    from scripts import stage0_embedding

    monkeypatch.setenv("LOCAL_EMBEDDING_DIR", str(tmp_path))
    monkeypatch.setattr(stage0_embedding, "prepare", lambda _: pytest.fail("unexpected download"))
    encoder = LocalMultilingualEmbedder()
    assert encoder.model_dir == tmp_path and encoder.dim == 384
    with pytest.raises(RuntimeError, match="LOCAL_EMBEDDING_DIR"):
        encoder.embed(["查询"])


def synthetic_index(tmp_path, files, embedder=None):
    root = populate(tmp_path / "source", files)
    return root, build_index(root, REPO, SHA, tmp_path / "idx", embedder=embedder or HashEmbedder())


def test_generic_names_do_not_crowd_out_semantic_hit(tmp_path):
    from code_harness.graph.store import _rank_score, asks_for_tests

    class KnownAlignment:
        dim = 2
        model_id = "two-dimensional-test"

        def embed(self, texts):
            return [
                [1, 0] if "reconnect" in text or "断线重试" in text else [0, 1] for text in texts
            ]

    files = {f"tests/fake{i}.py": "def send(): return 'send send send'" for i in range(16)}
    files["delivery.py"] = "def reconnect(): return True"
    root, idx = synthetic_index(tmp_path, files, KnownAlignment())
    assert _rank_score([3, 3, 0, -1]).tolist() == [1, 1, 0, 0]
    assert idx.definitions["send"] == 16
    assert asks_for_tests("show send fixtures")
    best = idx.search("send 断线重试")[0]
    assert best.node.file_path == "delivery.py" and not best.exact
    hits = idx.search("send", 12)
    assert not any(h.unique for h in hits)
    # Same tied BM25 vote, plus 1/16 for the homonym. Test paths are
    # discounted only when the query does not explicitly request tests.
    for query, factor in [("send", 0.5), ("send 测试", 1)]:
        hit = next(h for h in idx.search(query, 40) if h.exact)
        assert hit.score == pytest.approx((1 + 1 / 16) * factor)
    result = retrieve(idx, root, "send 失败会如何处理重连？", baseline="B1")
    assert result.confidence < 0.45
    assert not result.graph.nodes and not result.escalated


def test_mixed_script_confidence_and_missing_identifiers():
    from code_harness.router.retrieval import _strength

    e = SimpleNamespace(file_path="src/worker.py", excerpt="def render(): pass")
    assert _strength("render 渲染异常会丢弃哪些字段", [e], True, 0.85) < 0.65
    assert _strength("render supports AbsentBackend", [e], True, 0.99) == 0
    assert _strength("render", [e], True) == 0.95
    assert _strength("render", [e], False) < 0.65


@pytest.mark.parametrize(
    "query",
    [
        "之前指南建议用批量模式，如今的实现也是这样吗",
        "旧版指南提到热更新，当前行为是什么",
        "The legacy documentation says X. Is that still correct?",
    ],
)
def test_implicit_comparison(query):
    assert classify_query(query).route_type == "CONFLICT_AUDIT"
    assert classify_query("现在如何传递参数").route_type == "DEEP_MULTI_HOP"


def test_disambiguation_preserves_graph_and_tool_limits(tmp_path):
    from code_harness.router.retrieval import _expand

    root, idx = synthetic_index(
        tmp_path,
        {
            "aaa.py": "# import RenderEngine\n" * 18,
            "consumer.py": "from renderer import RenderEngine\npipeline = RenderEngine()",
            "renderer.py": "class RenderEngine:\n    def a(self): pass\n    def apply_filter(self): pass",
            "codec.py": "class Codec:\n    def encode(self): pass\n    def reset(self): pass",
        },
    )
    hits = grep_symbol(root, "RenderEngine", pins=idx.graph.pins, diversify=True)
    assert hits[0] == ("consumer.py", 2)
    assert len({file for file, _ in hits}) == len(hits)
    seeds = [n.node_id for n in idx.graph.nodes.values() if n.symbol in {"Codec", "RenderEngine"}]
    graph, _ = _expand(idx, seeds, HarnessPolicy(deep_k=4, max_hops=1), {}, "filter")
    assert len(graph.nodes) == 4
    assert "apply_filter" in {n.symbol for n in graph.nodes}
    assert len({n.file_path for n in graph.nodes[2:]}) == 2


def test_document_reference_must_resolve_to_one_pinned_source(tmp_path):
    from code_harness.router.retrieval import _linked_chunk
    from code_harness.router.tools import source_links

    root, idx = synthetic_index(
        tmp_path,
        {
            "one/src/queue.py": "def push(): return 1",
            "two/src/queue.py": "def push(): return 2",
            "one/src/stream.py": "def stream(): return 3",
        },
    )
    assert not list(source_links("../src/stream.py"))
    assert not list(source_links("/src/stream.py"))
    assert _linked_chunk(idx, "Read src/queue.py push", "queue") is None
    assert _linked_chunk(idx, "Read src/secret.py", "secret") is None
    assert _linked_chunk(idx, "Read src/stream.py stream()", "stream")[:2] == (
        "one/src/stream.py",
        1,
    )
    assert _linked_chunk(idx, "Read src/stream.py", "unrelated") is None


def test_validated_file_anchors_and_redundant_labels(repo, index):
    from code_harness.router import gate_generation

    found = retrieve(index, repo, "launch")
    found.evidence = [e for e in found.evidence if e.symbol == "launch"]
    assert found.evidence[0].start_line == 7
    good = [claim(symbol=name) for name in ("app.py", "app", "launch")]
    bad = [claim(symbol="bogus"), claim(start=6)]

    def gate(extra, text="ok"):
        draft = MockExecutor([*good, *bad, *extra]).execute("launch", [])
        draft.answer = text
        return gate_generation(index, repo, found, HarnessPolicy(), draft)[:2]

    text, refs = gate([])
    assert text == "ok" and [c.symbol for c in refs] == ["app.py", "app", "launch"]
    for invalid in (claim("missing.py"), claim(start=0), claim(end=11), claim(start=1, end=1)):
        assert gate([invalid])[0].startswith("ABSTAIN")
    assert not gate([], "app.py:L6")[1]
    assert not gate([], "unknown.py:1")[1]
    found.route_type = "CONFLICT_AUDIT"
    assert not gate([])[1]
    assert not verify_citation(repo, REPO, SHA, claim(end=11, symbol="app")).symbol_hit


def test_cross_language_support_and_precise_tokens():
    from code_harness.router.retrieval import _focus, _strength

    required, words = _focus("task config 的 allowed-tools 在 SKILL.md 吗")
    assert required == ["allowed-tools"]
    assert words == ["allowed-tools", "SKILL.md", "task", "config"]
    item = SimpleNamespace(file_path="src/pool.py", excerpt="def release_buffer(): pass")
    assert _strength("释放缓冲区", [item], False, 0.6) >= 0.45
    assert _strength("释放缓冲区", [item], False, 0.6, ["release", "buffer"]) >= 0.70
    assert _strength("释放缓冲区", [item], False, 0.1, ["release", "buffer"]) < 0.45
    assert _strength("哪里定义 release_buffer", [item], True, 0.65) >= 0.7
    for literal in ("ghost_buffer", "GhostPool", "ghost-mode", "ghost()", "pool.ghost_limit"):
        assert _strength(f"支持 {literal}", [item], True, 1, ["release", "buffer"]) == 0


def test_expansion_separation_and_deep_file_window(tmp_path):
    from code_harness.router.retrieval import _excerpt

    root, idx = synthetic_index(tmp_path, {
        "manual.md": "intro\n" * 92 + "release_buffer releases the pool\n",
        "entry.py": "def release_buffer(): pass",
    })
    node = next(n for n in idx.graph.nodes.values() if n.file_path == "manual.md" and n.end_line == 93)
    window = _excerpt(root, node, idx.graph.pins, ["release_buffer"])
    assert window.start_line > 40 and window.end_line == 93 and "release_buffer" in window.excerpt
    calls = []

    def plan(query):
        calls.append(query)
        return ["release", "buffer", "pool"], Usage(
            step="plan", prompt_tokens=1, completion_tokens=1, cost_usd=0.001, latency_ms=1
        )

    retrieve(idx, root, "释放缓冲区", baseline="B1", planner=plan)
    retrieve(idx, root, "release_buffer", baseline="B2", planner=plan)
    assert not calls
    for baseline in ("B2", "B3"):
        result = retrieve(idx, root, "如何释放缓冲区", baseline=baseline, planner=plan)
        assert sum(x.step == "plan" for x in result.usage) == 1
        assert any(e.file_path == "manual.md" and e.end_line == 93 for e in result.evidence)
        assert any(x.step.startswith("L3 grep_symbol") for x in result.usage)
    assert len(calls) == 2
    raw = retrieve(idx, root, "如何释放缓冲区")
    assert not any(x.step.startswith("L3 grep_symbol") for x in raw.usage)


def test_original_hits_control_route_and_survive_new_high_scoring_hits(tmp_path, monkeypatch):
    from code_harness.router.retrieval import _fuse

    root, idx = synthetic_index(tmp_path, {
        "core.py": "def launch(): return 1",
        "alt.py": "def resolve(): return 2",
    })
    first = idx.search("launch", 1)[0].model_copy(update={"cosine": 0.8})
    extra = idx.search("resolve", 1)[0].model_copy(update={"cosine": 1, "score": 10})
    duplicate = first.model_copy(update={"score": 20})
    assert _fuse([first], [duplicate, extra], 2) == [first, extra]
    assert _fuse([first], [extra], 1) == [first]
    searches, plans = [], []

    def search(text, k, *, exact):
        searches.append(text)
        return [extra] if text == "resolve return" else [first]

    def planner(text):
        plans.append(text)
        return ["resolve", "return"], Usage(
            step="expand_query", prompt_tokens=8, completion_tokens=3, cost_usd=0.001, latency_ms=1
        )

    monkeypatch.setattr(idx, "search", search)
    fast = retrieve(idx, root, "launch() 在哪里", planner=planner)
    assert fast.route_type == "FAST_SINGLE_HOP" and not plans
    assert searches == ["launch() 在哪里"]
    for text, route in (("launch 参数", "DEEP_MULTI_HOP"), ("launch 冲突", "CONFLICT_AUDIT")):
        deep = retrieve(idx, root, text, planner=planner)
        assert deep.route_type == route and deep.escalated == (route == "DEEP_MULTI_HOP")
        assert searches[-2:] == [text, "resolve return"] and plans.count(text) == 1
        assert deep.evidence[:1] == fast.evidence
        assert any(e.file_path == "alt.py" for e in deep.evidence[1:])
        assert deep.graph.nodes[0].symbol == "launch"
        assert sum(u.step == "expand_query" for u in deep.usage) == 1


def test_grep_prefers_question_then_local_source_then_unique_definition(tmp_path):
    from code_harness.router.retrieval import _grep_pattern

    root, idx = synthetic_index(tmp_path, {
        "cache.py": "class StreamCache:\n    mode = 'Buffered'",
        "unrelated.py": "# postpones",
        "guide.md": "README mentions deferring",
    })
    hits = idx.search("StreamCache", 1)
    node = hits[0].node
    result = SimpleNamespace(
        evidence=[SimpleNamespace(excerpt="StreamCache")],
        graph=SimpleNamespace(nodes=[node]),
    )

    def pattern(text, words, anchors=(node,)):
        return _grep_pattern(idx, root, text, result, hits, anchors, words)

    for terms in (["postpones", "buffered"], ["deferring", "unrelated"]):
        assert pattern("StreamCache 和 flush_pending()", terms) == "flush_pending"
        assert pattern("StreamCache 如何运行", terms) == "StreamCache"
        assert pattern("task config 的 manual.md", terms) == "manual.md"
        assert pattern("支持 safe-mode", terms) == "safe-mode"
    assert pattern("如何缓冲", ["postpones", "buffered"]) == "Buffered"
    assert pattern("如何缓冲", ["buffered", "streamcache"]) == "StreamCache"
    assert pattern("如何缓冲", ["postpones"], ()) == "StreamCache"
    result.graph.nodes.clear()
    assert pattern("如何缓冲", ["postpones"], ()) is None


def test_unmatched_synonyms_cannot_dilute_confidence_or_supply_missing_literals():
    from code_harness.router.retrieval import _strength

    item = SimpleNamespace(file_path="engine.py", excerpt="def render(): return frame")
    for text in ("怎样生成画面", "render 如何生成画面"):
        def confidence(words):
            return _strength(text, [item], False, 0.38, words)

        assert confidence(["frame"]) == confidence(["frame", "buffer", "pixels", "canvas"])
        assert confidence(["frame"]) >= 0.45
        assert confidence([]) == confidence(["absent", "unseen"])
        assert confidence(["render", "frame", "return"]) <= confidence([]) + 0.25
    assert _strength("支持 render_v2", [item], True, 1, ["frame", "render", "return"]) == 0


def test_chinese_function_words_cannot_generate_partial_matches():
    from code_harness.graph.store import terms

    assert not terms(
        "为什么 什么 怎么 如何 是否 能否 可以 需要 看不到 看不 不到 哪些 哪个 多少 怎样 "
        "还是 或者 以及 因为 所以 如果 但是 不过 已经 现在 目前 这个 那个 这些 那些 "
        "一个 一次 一下 其中 关于 通过 进行 时候 的话"
    )
    technical = "默认 检查 队列 冲突 超时 缓存 异步 快照 代理 工具 插件".split()
    assert set(technical) <= set(terms("为什么看不到" + "或者".join(technical)))
    assert terms("如何检查缓存") == terms("检查缓存")


def test_community_and_root_doc_discount_is_contextual(tmp_path, monkeypatch):
    from code_harness.graph.store import SparseIndex

    # Isolate the document priors from BM25 length normalization on filenames.
    monkeypatch.setattr(SparseIndex, "bm25", lambda self, q: [1.0] * len(self.chunks))

    class Constant:
        dim, model_id = 2, "constant"

        def embed(self, texts):
            return [[1, 0]] * len(texts)

    docs = ["CODE_OF_CONDUCT.md", "CONTRIBUTING.md", "LICENSE.md", "SECURITY.md", "CHANGELOG.md"]
    _, idx = synthetic_index(
        tmp_path, dict.fromkeys([*docs, "README_zh.md", "docs/guide.md"], "zeta"), Constant()
    )
    for q, discount in [("zeta", 0.65), ("zeta README", 1)]:
        scores = {h.node.file_path: h.score for h in idx.search(q, 32)}
        assert scores["README_zh.md"] == pytest.approx(discount * scores["docs/guide.md"])
        for name in docs:
            assert scores[name] == pytest.approx(0.3 * scores["docs/guide.md"])
    _, only = synthetic_index(tmp_path / "solo", {"README.md": "zeta"}, Constant())
    assert only.search("zeta")[0].score == 2


def test_two_questions_and_lifecycle_preserve_stronger_routes():
    for query in (
        "谁接收？谁处理?",
        "where? when?",
        "哪个钩子交给下游",
        "队列已满",
        "捕获异常",
        "组装与裁剪",
        "抛出错误",
        "先后顺序",
        "中间件回调",
        "回退降级",
        "之前与之后",
        "dispatch",
        "handoff",
        "fallback",
        "propagation",
        "lifecycle",
        "middleware",
        "hooks",
    ):
        assert classify_query(query).route_type == "DEEP_MULTI_HOP"
    assert classify_query("文档冲突？实现是什么？").route_type == "CONFLICT_AUDIT"
    assert classify_query("虚构钩子？在哪？").route_type == "OUT_OF_SCOPE"
    assert classify_query("缓存默认值？").route_type == "FAST_SINGLE_HOP"


def test_generic_words_never_drive_grep(tmp_path):
    from code_harness.router.retrieval import LOW_PRIORITY, _grep_pattern

    root, idx = synthetic_index(tmp_path, {"a.ts": "export function check() { return true }"})
    hits = idx.search("check")
    result = SimpleNamespace(evidence=[], graph=SimpleNamespace(nodes=[hits[0].node]))
    for name in LOW_PRIORITY:
        assert _grep_pattern(idx, root, name + "()", result, hits, [], ["check"]) is None
        assert (
            _grep_pattern(idx, root, name + " parsePacket", result, hits, [], []) == "parsePacket"
        )


@pytest.mark.parametrize("path", ["src/pool.ts", "guide/transactions.md"])
@pytest.mark.parametrize("query", ["如何释放", "如何释放 buffer"])
def test_long_file_bm25_reread_with_fused_keywords_and_no_grep(tmp_path, path, query):
    from code_harness.router.retrieval import _dynamic

    text = (
        "import x from 'generic'\n"
        + "// filler\n" * 166
        + "缓存过期后释放链接\n"
        + "// filler\n" * 70
    )
    root, idx = synthetic_index(tmp_path, {path: text})
    result = SimpleNamespace(
        evidence=[SimpleNamespace(file_path=path, start_line=1, end_line=40, excerpt=text[:220])],
        graph=SimpleNamespace(nodes=[]),
        route_type="DEEP_MULTI_HOP",
        usage=[],
    )
    _dynamic(idx, root, query, result, HarnessPolicy(max_tool_steps=1), [], [], ["缓存过期"])
    assert len(result.usage) == 1 and len(result.evidence) == 2
    extra = result.evidence[-1]
    assert 40 < extra.start_line <= 168 <= extra.end_line
    assert 45 <= extra.end_line - extra.start_line + 1 <= 60
    assert "缓存过期" in extra.excerpt
    assert extra.excerpt == "\n".join(text.splitlines()[extra.start_line - 1 : extra.end_line])


def test_late_invocation_wins_over_import_and_reverse_graph_is_kept(tmp_path):
    root, idx = synthetic_index(
        tmp_path,
        {
            "producer.py": "def resolve_packet(): return 1",
            "queue.py": "from producer import resolve_packet\n"
            + "# filler\n" * 223
            + "def receive():\n    return resolve_packet()\n"
            + "# end\n" * 50,
            "guide.md": "# Usage\nCall resolve_packet for network input.",
        },
    )
    result = retrieve(idx, root, "Trace resolve_packet()", policy=HarnessPolicy(fast_k=1))
    assert {"DIRECT_CALLS", "DOC_MENTIONS", "IMPORTS"} <= {e.kind for e in result.graph.edges}
    assert any(
        e.file_path == "queue.py" and e.start_line <= 226 <= e.end_line for e in result.evidence
    )
    assert sum(u.step.startswith("L3") for u in result.usage) <= 3


def test_audit_independent_subsets_beyond_global_pool(tmp_path, monkeypatch):
    root, idx = synthetic_index(
        tmp_path,
        {
            "src/service.go": "package x\nfunc Rebalance() { /* shard relocation */ }",
            "guide.md": "initial notes",
            "docs/scaling.md": "# Tuning\nshard relocation on cluster resize",
            "options.yaml": "shard: relocation",
        },
    )
    hits = idx.search("Rebalance", 1)
    monkeypatch.setattr(idx, "search", lambda *args, **kwargs: hits)
    result = retrieve(
        idx,
        root,
        "Rebalance 冲突",
        policy=HarnessPolicy(fast_k=1, max_tool_steps=0),
        planner=lambda _: (
            ["shard", "relocation"],
            Usage(step="offline", prompt_tokens=1, completion_tokens=1, cost_usd=0, latency_ms=1),
        ),
    )
    assert {"src/service.go", "docs/scaling.md"} <= {e.file_path for e in result.evidence}
    assert not any(u.step.startswith("L3") for u in result.usage)


def test_dynamic_grep_uses_planned_terms_to_choose_between_invocations(tmp_path):
    from code_harness.router.retrieval import _dynamic

    text = (
        "import send from './client'\nsend('ok')\n"
        + "// filler\n" * 214
        + "send(retryPacket)\n"
        + "// more\n" * 40
    )
    root, idx = synthetic_index(tmp_path, {"client.ts": text})
    result = SimpleNamespace(
        evidence=[], graph=SimpleNamespace(nodes=[]), route_type="DEEP_MULTI_HOP", usage=[]
    )
    _dynamic(
        idx, root, "Trace send", result, HarnessPolicy(max_tool_steps=2), [], [], ["retryPacket"]
    )
    assert len(result.usage) == 2
    [item] = result.evidence
    assert item.start_line > 160 and "send(retryPacket)" in item.excerpt
    assert item.end_line - item.start_line == 49

"""Synthetic regressions for offline Stage 3A.1. No live clients or real datasets."""

import json
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from code_harness.batch.ledger import Ledger
from eval_suite import billing, wiring
from eval_suite._native import local_search
from eval_suite.b0_deeptutor import native_b0
from eval_suite.tests.native_probe import reply


def test_rag_scope_and_other_tools():
    args = {"kb_name": "attached", "query": "scheduling"}
    assert local_search(dict(name="rag", arguments=json.dumps(args)), "attached")
    for name, value in [
        ("exec", args),
        ("rag", args | {"kb_name": "other"}),
        ("rag", args | {"source_path": "private"}),
        ("rag", args | {"query": ""}),
        ("rag", "{"),
    ]:
        assert not local_search(dict(name=name, arguments=value), "attached")


@pytest.mark.parametrize(("rounds", "refusal"), [(2, False), (2, True), (3, False)])
def test_native_tool_roundtrip_is_metered(tmp_path, rounds, refusal):
    import os

    directory = os.environ.get("LOCAL_EMBEDDING_DIR")
    if not directory:
        pytest.skip("requires the staged multilingual directory")
    root = tmp_path / "source"
    root.mkdir()
    (root / "double.py").write_text("def double(x): return x * 2\n")
    (root / "square.ts").write_text("export const square = (n: number) => n * n;\n")
    calls = []

    def search(query):
        return (
            '<｜｜DSML｜｜ invoke name="rag">'
            f'<｜｜DSML｜｜ parameter name="query" string="true">{query}</｜｜DSML｜｜ parameter>'
            '<｜｜DSML｜｜ parameter name="kb_name" string="true">phase1a</｜｜DSML｜｜ parameter>'
            "</｜｜DSML｜｜ invoke>"
        )

    def create(**options):
        calls.append(options)
        frames = reply(**options)
        assert isinstance(frames, list)
        frame = frames[0]
        frame.usage.prompt_cache_hit_tokens = 0
        frame.usage.prompt_cache_miss_tokens = frame.usage.prompt_tokens
        if len(calls) < rounds:
            # Multiple tool calls in one response still authorize just one next generation.
            searches = search("double") if len(calls) == 1 else search("square")
            if rounds == 3 and len(calls) == 1:
                searches += "\n" + search("multiply input")
            frame.choices[
                0
            ].delta.content = (
                f"I will check.\n<｜｜DSML｜｜ calls>\n{searches}\n</｜｜DSML｜｜ calls>"
            )
        else:
            frame.created = 7200
            if refusal:
                frame.choices[0].delta.content = "ABSTAIN no evidence for the requested type."
        return frames

    provider = NS(chat=NS(completions=NS(create=create)))
    path = tmp_path / "mock.sqlite"
    billing.start_ledger(path, billing.CANARY_CAP)
    sampling = wiring.Sampling(model=wiring.MODEL)
    with closing(Ledger(path)) as db:
        meter = billing.Meter(db, wiring.PINS["dev"]["repo_id"], provider, canary=True)
        with native_b0(
            root,
            ["double.py", "square.ts"],
            sampling,
            meter,
            Path(directory),
            meter.cost,
            home=tmp_path / "native",
            timeout=90,
            max_rounds=rounds,
        ) as kb:
            req = wiring.runner.Request(
                "org/repo", "1" * 40, "Explain double", sampling, wiring.HarnessPolicy()
            )
            assert kb.embedder.dim == 384
            answer = wiring.invoke(meter, "answer", kb, req, key="B0-mock", folder=tmp_path)
            assert wiring.invoke(meter, "answer", kb, req, key="B0-mock", folder=tmp_path) == answer
            assert kb.audit["retrieval_calls"] == (4 if rounds == 3 else 2)
            assert kb.audit["blocked_tool_calls"] == 0
        assert "DSML" not in answer.text and answer.abstained == refusal
        assert ("ABSTAIN" if refusal else "Double the input") in answer.text
        assert len(calls) == rounds and "tools" not in calls[-1]
        for intermediate in calls[:-1]:
            assert [t["function"]["name"] for t in intermediate["tools"]] == ["rag"]
        assert any(m["role"] == "tool" and "return x * 2" in str(m) for m in calls[1]["messages"])
        assert answer.usage[0].prompt_tokens == 20 * rounds
        assert answer.usage[0].completion_tokens == 3 * rounds
        assert answer.usage[0].cost_usd == pytest.approx(0.0000048 * (rounds - 1) + 0.0000096)
        assert db.summary().budget_used_usd == pytest.approx(answer.usage[0].cost_usd)
        assert (
            db.db.execute("SELECT count(*) FROM charges WHERE actual IS NOT NULL").fetchone()[0]
            == rounds
        )
        with pytest.raises(RuntimeError):
            meter.after_retrieval()


def test_second_round_reserves_again_and_cannot_reopen_a_denial(tmp_path):
    from code_harness.batch.budget import RepoBudgetExceeded

    calls = []

    def create(**options):
        calls.append(options)
        return NS(
            model=wiring.MODEL,
            created=0,
            usage=NS(
                prompt_tokens=40,
                completion_tokens=5,
                prompt_cache_hit_tokens=0,
                prompt_cache_miss_tokens=40,
            ),
        )

    path = tmp_path / "mock.sqlite"
    billing.start_ledger(path, billing.RESERVE)
    with closing(Ledger(path)) as db:
        meter = billing.Meter(
            db, wiring.PINS["dev"]["repo_id"], NS(chat=NS(completions=NS(create=create)))
        )
        with pytest.raises(ValueError):
            meter.arm("bad", "judge", native_rounds=2)
        with pytest.raises(ValueError):
            meter.arm("bad", "answer", native_rounds=4)
        meter.arm("bounded", "answer", native_rounds=2)
        options = wiring.Sampling(model=wiring.MODEL).options()
        meter.create(**options)
        with pytest.raises(RuntimeError):
            meter.create(**options)
        meter.after_retrieval()
        with pytest.raises(RepoBudgetExceeded):
            meter.create(**options)
        with pytest.raises(RuntimeError):
            meter.after_retrieval()
        assert len(calls) == 1
        assert db.db.execute("SELECT stop_reason FROM run").fetchone()[0] == "BUDGET_EXCEEDED"


def synthetic_index(tmp_path, files, embedder=None):
    from code_harness.embeddings import HashEmbedder
    from code_harness.graph import build_index

    root = tmp_path / "repo"
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text)
    return root, build_index(
        root, "synthetic/sample", "2" * 40, tmp_path / "idx", embedder=embedder or HashEmbedder()
    )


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
    assert not any(h.unique for h in idx.search("send", 12))
    result = wiring.retrieve(idx, root, "send 失败会如何处理重连？", baseline="B1")
    assert result.confidence < 0.45
    assert not result.graph.nodes and not result.escalated


def test_mixed_script_confidence_and_missing_identifiers():
    from code_harness.router.retrieval import _strength

    e = NS(file_path="src/worker.py", excerpt="def render(): pass")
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
    from code_harness.router.policy import classify_query

    assert classify_query(query).route_type == "CONFLICT_AUDIT"
    assert classify_query("现在如何传递参数").route_type == "DEEP_MULTI_HOP"


def test_disambiguation_preserves_graph_and_tool_limits(tmp_path):
    from code_harness.router.retrieval import _expand
    from code_harness.router.tools import grep_symbol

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
    graph, _ = _expand(idx, seeds, wiring.RoutingPolicy(deep_k=4, max_hops=1), {}, "filter")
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


def test_gate_reasons_and_dev_only_private_draft(tmp_path):
    from code_harness.executor import ExecutionResult, RawCitation
    from code_harness.contracts import Usage
    from code_harness.router import gate_generation
    from eval_suite.wiring import record_dev_draft

    root, idx = synthetic_index(tmp_path, {"service.py": "def build_frame(): return 1"})
    policy = wiring.RoutingPolicy()
    found = wiring.retrieve(idx, root, "build_frame", policy=policy)
    draft = ExecutionResult(
        answer="I found a frame.",
        citations=[],
        usage=[Usage(step="mock", prompt_tokens=2, completion_tokens=1, cost_usd=0, latency_ms=0)],
    )

    def checked(reason):
        audit = {}
        text, claims, usage = gate_generation(idx, root, found, policy, draft, diagnostics=audit)
        assert text.startswith("ABSTAIN") and not claims
        assert audit["decision"] == reason
        assert "0 invalid" not in text

    checked("missing_citations")
    draft.citations = [
        RawCitation(file_path="service.py", start_line=1, end_line=1, symbol="wrong")
    ]
    checked("invalid_citation")
    draft.citations[0].symbol = "build_frame"
    found.route_type = "CONFLICT_AUDIT"
    checked("missing_conflict_side")
    found.confidence = 0
    checked("insufficient_evidence")

    captured = []
    req = wiring.runner.Request(
        idx.repo_id, idx.commit_sha, "build_frame", wiring.Sampling(), wiring.HarnessPolicy()
    )
    draft.answer = "ABSTAIN cannot verify"
    draft.citations = []
    final = wiring.graph_answer(
        idx,
        root,
        NS(execute=lambda *a, **k: draft),
        "B2",
        req,
        record=lambda *a: captured.append(a),
    )
    assert final.abstained and captured[0][-1]["model_abstained"]
    assert captured[0][-1]["decision"] == "missing_citations"
    assert "cannot verify" not in final.text
    meter = NS(operation="sample")
    with pytest.raises(PermissionError):
        record_dev_draft(tmp_path, meter, "B2", req, draft, {})
    assert not (tmp_path / "drafts").exists()
    pin = wiring.PINS["dev"]
    req = NS(repo_id=pin["repo_id"], commit_sha=pin["commit_sha"], query="hidden input")
    record_dev_draft(tmp_path, meter, "B2", req, draft, captured[0][-1])
    out = tmp_path / "drafts/sample.json"
    assert json.loads(out.read_text())["draft"]["answer"] == draft.answer
    assert req.query not in out.read_text()
    draft.answer = "/" + "home/" + "private"
    record_dev_draft(tmp_path, meter, "B2", req, draft, {})
    assert json.loads(out.read_text())["draft"] is None


def test_offline_hits_do_not_credit_unseen_lines_or_other_files():
    from eval_suite.offline_canary import visible_hit

    gold = NS(file_path="mail.py", start_line=8, end_line=8, symbol="deliver")
    item = NS(file_path="mail.py", start_line=7, end_line=9, excerpt="# deliver\npass\npass")
    assert not visible_hit(item, gold)
    item.excerpt = "# prior\ndef deliver():\n   pass"
    assert visible_hit(item, gold)
    item.file_path = "stub.py"
    assert not visible_hit(item, gold)

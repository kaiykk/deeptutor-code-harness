"""Isolated DeepTutor process. Scope providers and observe native outputs only."""

import asyncio
from contextlib import redirect_stdout
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import re
import runpy
import sys
from unittest.mock import patch


def single_turn(result):
    """Enforce tool_choice=none after DeepTutor's text-channel DSML parser, too."""
    if not result.tool_calls:
        return result
    # DeepTutor removes the invokes, but only recognizes the older tool_calls
    # envelope. Preserve all user-visible prose, including incomplete answers.
    envelope = re.compile(r"</?[^>]*DSML[^>]*?\bcalls\s*>", re.IGNORECASE)
    # A tool-only turn is an observable failure, never a successful abstention.
    text = envelope.sub("", result.text).strip()
    visible = envelope.sub("", result.visible_text).strip()
    missing = "[Blocked tool call with no answer]"
    return replace(
        result,
        text=text or visible or missing,
        visible_text=visible or text or missing,
        tool_calls=[],
    )


def local_search(call, kb):
    """Only allow a plain search of this turn's attached corpus, including DSML calls."""
    if call.get("name") != "rag":
        return False
    args = call.get("arguments")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return False
    return (
        isinstance(args, dict)
        and args.get("kb_name") == kb
        and isinstance(args.get("query"), str)
        and bool(args["query"].strip())
        and all(k in ("kb_name", "query") or v is None for k, v in args.items())
    )


def run(data):
    from deeptutor.knowledge.initializer import KnowledgeBaseInitializer
    from deeptutor.knowledge.manager import KnowledgeBaseManager
    from deeptutor.services.embedding.config import EmbeddingConfig, embedding_config_scope
    from deeptutor.services.llm.config import LLMConfig, set_scoped_llm_config
    from deeptutor.services.rag.pipelines.llamaindex.document_loader import LlamaIndexDocumentLoader
    from deeptutor.services.rag.pipelines.llamaindex.config import (
        chunk_geometry,
        default_top_k,
        retrieval_config_from_settings,
    )
    from deeptutor.services.rag.pipelines.llamaindex.pipeline import LlamaIndexPipeline
    from deeptutor.services.rag.pipelines.llamaindex.retrievers import bm25_available

    url = data["url"]
    set_scoped_llm_config(
        LLMConfig(
            model=data["model"], base_url=url, api_key="", provider_mode="local", temperature=0
        )
    )
    embedding = EmbeddingConfig(
        model=data["embedding_model"],
        dim=data["embedding_dim"],
        api_key="",
        provider_mode="local",
        base_url=url,
        effective_url=url + "/embeddings",
    )
    base = Path(os.environ["DEEPTUTOR_HOME"]) / "data/knowledge_bases"
    kb = data["kb"]
    raw = base / kb / "raw"
    loaded, hits = set(), []
    load = LlamaIndexDocumentLoader.load
    to_result = LlamaIndexPipeline._nodes_to_result

    def relative(metadata):
        path = Path(metadata.get("file_path") or ".")
        return path.relative_to(raw).as_posix() if path.is_relative_to(raw) else ""

    async def observe_load(*args, **kwargs):
        docs = await load(*args, **kwargs)
        loaded.update(relative(d.metadata or {}) for d in docs)
        return docs

    def observe_results(self, query, nodes):
        result = to_result(self, query, nodes)
        hits.append([(relative(n.node.metadata or {}), n.node.text) for n in nodes])
        if any(path and text for path, text in hits[-1]):
            (Path(os.environ["DEEPTUTOR_HOME"]) / "retrieved").touch()
        return result

    with embedding_config_scope(embedding):
        config = retrieval_config_from_settings()
        if (
            chunk_geometry(),
            default_top_k(),
            config.profile,
            config.vector_top_k_multiplier,
            config.bm25_top_k_multiplier,
            config.fusion_num_queries,
            config.reranker_model,
        ) != ((512, 50), 5, "hybrid", 2, 2, 1, ""):
            raise RuntimeError("B0 defaults differ from ADR-005")
        if data["operation"] == "ingest":
            # Mirror native relative-path upload. The parent staged only allowed
            # files under raw/, without flattening, renaming or changing bytes.
            manager = KnowledgeBaseManager(base_dir=str(base))
            init = KnowledgeBaseInitializer(kb, base_dir=str(base), rag_provider="llamaindex")
            init.create_directory_structure()
            with patch.object(LlamaIndexDocumentLoader, "load", observe_load):
                asyncio.run(init.process_documents())
            manager.update_kb_status(name=kb, status="ready")
            return {"loaded": sorted(loaded - {""}), "bm25_available": bm25_available()}

        sys.argv = [
            "deeptutor_cli",
            "run",
            "chat",
            data["prompt"],
            "--kb",
            kb,
            "--language",
            "zh",
            "--format",
            "json",
        ]
        from deeptutor.agents.loop.agent_loop import AgentLoop
        from deeptutor.services.session.turns.title_service import SessionTitleService

        call_llm = AgentLoop._call_llm
        blocked = 0
        rounds = 0
        limit = data.get("max_rounds", 1)

        async def bounded_turn(*args, **kwargs):
            nonlocal blocked, rounds
            if rounds >= limit:
                raise RuntimeError("native turn limit reached")
            rounds += 1
            result = await call_llm(*args, **kwargs)
            calls = result.tool_calls
            if rounds < limit and len(calls) <= 3 and all(local_search(c, kb) for c in calls):
                return result
            blocked += len(result.tool_calls)
            return single_turn(result)

        async def skip_session_title(*args, **kwargs):
            # Post-DONE UI metadata would spend a second request for each isolated CLI session.
            return None

        output = io.StringIO()
        with (
            redirect_stdout(output),
            patch.object(LlamaIndexPipeline, "_nodes_to_result", observe_results),
            patch.object(AgentLoop, "_call_llm", bounded_turn),
            patch.object(SessionTitleService, "_maybe_generate_session_title", skip_session_title),
        ):
            try:
                runpy.run_module("deeptutor_cli", run_name="__main__")
            except SystemExit as exc:
                if exc.code:
                    raise
        return {"events": output.getvalue(), "hits": hits, "blocked_tool_calls": blocked}


if __name__ == "__main__":
    result = run(json.load(sys.stdin))
    print("NATIVE_RESULT=" + json.dumps(result))

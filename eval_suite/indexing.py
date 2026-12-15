"""Phase 1A local-only preparation. No questions, credentials or provider required."""

import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from time import monotonic

from code_harness.batch.repository import RepoSpec, scan_repo, shallow_clone
from code_harness.embeddings import BgeM3Embedder
from code_harness.graph import build_index
from code_harness.graph.files import ALLOWED, allowed
from scripts.check_publish_hygiene import findings
from .b0_deeptutor import native_b0, supported_path
from .datasets.validate_dataset import CLONES, PINS, ROOT
from .evolution.blind_lock import require_blind
from .scoring.judges import Sampling

CANARY = ROOT / ".cache/stage3a_canary"
MODEL = "deepseek-flash"


def prepare_tree(split, folder):
    if split != "dev":
        require_blind()
    repo = RepoSpec(**PINS[split])
    root = CLONES / repo.repo_id.split("/")[-1]
    shallow_clone(repo, root, 300)
    scan = scan_repo(root)
    if scan.quarantine_reason:
        raise ValueError("repository not admitted")
    tree = subprocess.check_output(["git", "-C", root, "ls-tree", "-rz", repo.commit_sha])
    blobs = {}
    for entry in tree.split(b"\0"):
        if entry:
            info, name = entry.split(b"\t", 1)
            mode, _, oid = info.split()
            if mode in (b"100644", b"100755"):
                blobs[os.fsdecode(name)] = oid.decode()
    clean = folder / "snapshot"
    clean.mkdir(parents=True, exist_ok=True)
    pins = {}
    for name, content in scan.files.items():
        path = Path(name)
        if (
            not supported_path(name)
            or path.suffix.lower() not in ALLOWED
            or not all(map(allowed, path.parts))
            or not content.strip()
        ):
            continue
        data = content.encode()
        if any(findings(data, ())):
            continue
        if hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != blobs.get(name):
            raise ValueError("checkout differs from pin")
        dest = clean / path
        if dest.resolve() != dest:
            raise ValueError("unsafe snapshot")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            dest.write_bytes(data)
        if dest.read_bytes() != data:
            raise ValueError("snapshot changed")
        pins[name] = hashlib.sha256(data).hexdigest()
    if (
        not pins
        or {p.relative_to(clean).as_posix() for p in clean.rglob("*") if p.is_file()} != pins.keys()
    ):
        raise ValueError("unexpected snapshot inventory")
    (folder / "filter.json").write_text(
        json.dumps(
            dict(
                repo_id=repo.repo_id,
                commit_sha=repo.commit_sha,
                batch_admitted=len(scan.files),
                batch_skips=scan.skipped,
                filtered_files=len(pins),
                common_excluded=len(scan.files) - len(pins),
            )
        )
    )
    return clean, pins


class CachedM3(BgeM3Embedder):
    """Reuse only exact input bytes. Interrupted multi-hour jobs keep committed batches."""

    def __init__(self, folder):
        super().__init__()
        self.indexing = True
        self.db = sqlite3.connect(folder / "bge-m3.sqlite", check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS vectors(k BLOB PRIMARY KEY, v BLOB NOT NULL)")

    def encode_missing(self, texts):
        return super().embed(texts)

    def embed(self, texts):
        import numpy as np

        if not self.indexing:
            return super().embed(texts)
        keys = [hashlib.sha256(t.encode()).digest() for t in texts]
        vectors = {}
        missing = {}
        for key, text in zip(keys, texts):
            row = self.db.execute("SELECT v FROM vectors WHERE k=?", (key,)).fetchone()
            if row:
                vectors[key] = np.frombuffer(row[0], dtype=np.float32)
            else:
                missing[key] = text
        if missing:
            result = self.encode_missing(list(missing.values()))
            with self.db:
                for key, vector in zip(missing, result, strict=True):
                    vectors[key] = vector
                    self.db.execute(
                        "INSERT OR IGNORE INTO vectors VALUES(?,?)", (key, vector.tobytes())
                    )
        return np.stack([vectors[k] for k in keys])


def graph_index(folder, split, clean, pins, embedder):
    from tokenizers import Tokenizer

    start = monotonic()
    pin = PINS[split]
    tokenizer = Tokenizer.from_file(str(embedder.model_dir / "tokenizer.json"))
    tokenizer.no_padding()
    index = build_index(
        clean,
        pin["repo_id"],
        pin["commit_sha"],
        folder / "index",
        embedder=embedder,
        length_key=lambda text: len(tokenizer.encode(text).ids),
    )
    if index.graph.pins != pins:
        raise ValueError("B0 and graph scopes differ")
    stats = folder / "graph_stats.json"
    if not stats.exists():
        stats.write_text(
            json.dumps(
                dict(
                    indexing_s=monotonic() - start,
                    nodes=len(index.graph.nodes),
                    edges=len(index.graph.edges),
                    chunks=len(index.sparse.chunks),
                    degraded_files=sum(index.graph.parse_degraded.values()),
                )
            )
        )
    return index


def native(folder, clean, pins, embedder, client, price, *, max_rounds=1):
    return native_b0(
        clean,
        pins,
        Sampling(model=MODEL),
        client,
        embedder.model_dir,
        price,
        timeout=86400,
        home=folder / "native",
        encode=embedder.embed,
        max_rounds=max_rounds,
    )


def prepare_canary(*, coreml=False):
    from types import SimpleNamespace

    clean, pins = prepare_tree("dev", CANARY)
    encoder = AcceleratedM3(CANARY, 768) if coreml else CachedM3(CANARY)
    # Embeddings are local. Ingestion has no chat transport or credentials.
    offline = SimpleNamespace(base_url="https://api.deepseek.com")
    with native(CANARY, clean, pins, encoder, offline, None) as kb:
        print("B0 indexed", kb.audit["loaded"], flush=True)
    index = graph_index(CANARY, "dev", clean, pins, encoder)
    print("Graph indexed", len(index.sparse.chunks), flush=True)


class AcceleratedM3(CachedM3):
    """Optional static CoreML batches on Apple Silicon. Never shorten an input to fit."""

    def __init__(self, folder, width):
        super().__init__(folder)
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.width = width
        self.tokenizer = Tokenizer.from_file(str(self.model_dir / "tokenizer.json"))
        self.tokenizer.no_padding()
        self.tokenizer.no_truncation()
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 4
        opts.log_severity_level = 3
        opts.add_free_dimension_override_by_name("batch_size", 2)
        opts.add_free_dimension_override_by_name("sequence_length", width)
        provider = (
            "CoreMLExecutionProvider",
            dict(ModelFormat="MLProgram", MLComputeUnits="ALL", EnableOnSubgraphs="1"),
        )
        self.session = ort.InferenceSession(
            str(self.model_dir / "model.onnx"), opts, providers=[provider, "CPUExecutionProvider"]
        )
        if self.session.get_providers()[0] != provider[0]:
            raise RuntimeError("CoreML unavailable")
        probe = ["def foo(x): return x + 2", "数据 " * (width // 4)]
        target = self._encode(probe)
        actual = self._pair([t.ids for t in self.tokenizer.encode_batch(probe)])
        cosine = (target * actual).sum(axis=1)
        if not np.all(cosine > 0.999):
            raise ValueError("provider drift")
        print("ONNX comparison", width, cosine.tolist(), flush=True)

    def _pair(self, rows):
        import numpy as np

        ids = np.ones((2, self.width), dtype=np.int64)
        mask = np.zeros_like(ids)
        for i, row in enumerate(rows):
            ids[i, : len(row)] = row
            mask[i, : len(row)] = 1
        if len(rows) == 1:
            ids[1], mask[1] = ids[0], mask[0]
        outputs = self.session.run(
            ["sentence_embedding"], dict(input_ids=ids, attention_mask=mask)
        )[0]
        return outputs / np.linalg.norm(outputs, axis=1, keepdims=True)

    def encode_missing(self, texts):
        import numpy as np

        ids = [t.ids for t in self.tokenizer.encode_batch(texts)]
        fit = [i for i, row in enumerate(ids) if len(row) <= self.width]
        other = [i for i, row in enumerate(ids) if len(row) > self.width]
        outputs = np.empty((len(texts), 1024), dtype=np.float32)
        for i in range(0, len(fit), 2):
            pair = fit[i : i + 2]
            outputs[pair] = self._pair([ids[j] for j in pair])[: len(pair)]
        if other:
            outputs[other] = self._encode([texts[i] for i in other])
        if not np.isfinite(outputs).all():
            raise ValueError("invalid provider output")
        return outputs

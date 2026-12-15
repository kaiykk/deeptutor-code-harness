"""Phase 1A local-only preparation. No questions, credentials or provider required."""

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from time import monotonic

from code_harness.batch.repository import RepoSpec, scan_repo, shallow_clone
from code_harness.embeddings import LocalMultilingualEmbedder
from code_harness.graph import build_index
from code_harness.graph.files import ALLOWED, allowed
from scripts.check_publish_hygiene import findings
from .b0_deeptutor import native_b0, supported_path
from .datasets.validate_dataset import CLONES, PINS, ROOT
from .evolution.blind_lock import require_blind
from .scoring.judges import Sampling

LEGACY = ROOT / ".cache/stage3a_canary"
CANARY = ROOT / ".cache/stage3a_v2"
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


class CachedMiniLM(LocalMultilingualEmbedder):
    """Cache exact inputs during ingestion. Keep both cold builds independent."""

    def __init__(self, folder, *, graph=False):
        super().__init__()
        self.indexing = True
        name = "graph-embeddings-minilm-l12.sqlite" if graph else "embeddings-minilm-l12.sqlite"
        self.db = sqlite3.connect(folder / name, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS vectors(k BLOB PRIMARY KEY, v BLOB NOT NULL)")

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
                vector = np.frombuffer(row[0], dtype=np.float32)
                if vector.shape != (self.dim,) or not np.isfinite(vector).all() or not vector.any():
                    raise ValueError("Invalid cached MiniLM vector")
                vectors[key] = vector
            else:
                missing[key] = text
        if missing:
            result = super().embed(list(missing.values()))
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
                    vectors=len(index.vectors),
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
        embedder=embedder,
        max_rounds=max_rounds,
    )


def prepare_canary():
    from types import SimpleNamespace

    clean, pins = prepare_tree("dev", CANARY)
    encoder = CachedMiniLM(CANARY)
    # Embeddings are local. Ingestion has no chat transport or credentials.
    offline = SimpleNamespace(base_url="https://api.deepseek.com")
    with closing(encoder.db), native(CANARY, clean, pins, encoder, offline, None) as kb:
        print("B0 indexed", kb.audit["loaded"], flush=True)
    encoder = CachedMiniLM(CANARY, graph=True)
    with closing(encoder.db):
        index = graph_index(CANARY, "dev", clean, pins, encoder)
    print("Graph indexed", len(index.sparse.chunks), flush=True)

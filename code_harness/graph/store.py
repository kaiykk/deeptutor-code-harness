"""Immutable per-revision graph, sparse postings and normalized dense vectors."""

import hashlib
import json
import math
import re
import subprocess
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import quote

from pydantic import BaseModel

from code_harness.contracts import GraphNode
from code_harness.embeddings import Embedder, LocalMultilingualEmbedder

from .builder import Graph, build_graph
from .files import DOCS, LANGUAGES, read_source


# Split before forming bigrams so 看不到 does not leak 看不 / 不到 or
# spurious bigrams across the boundary with a neighbouring technical term.
ZH_FUNCTION_WORDS = re.compile(
    "为什么|什么|怎么|如何|是否|能否|可以|需要|看不到|看不|不到|哪些|哪个|多少|怎样|还是|或者"
    "|以及|因为|所以|如果|但是|不过|已经|现在|目前|这个|那个|这些|那些|一个|一次|一下|其中"
    "|关于|通过|进行|时候|的话"
)
COMMUNITY_DOC = re.compile(
    r"(?:code[_-]of[_-]conduct|contributing|licen[sc]e|changelog|security)(?:[._-].*)?", re.I
)


def namespace(repo_id: str, commit_sha: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}", commit_sha):
        raise ValueError("Expected a pinned commit SHA")
    if (
        repo_id.startswith("FIXTURE_")
        or not re.fullmatch(r"[\w.-]+(?:/[\w.-]+)*", repo_id)
        or any(p in {".", ".."} for p in repo_id.split("/"))
    ):
        raise ValueError("Invalid repository ID")
    # Include a digest even on case-insensitive filesystems.
    suffix = hashlib.sha256(repo_id.encode()).hexdigest()[:16]
    return f"{quote(repo_id, safe='')[:120]}-{suffix}__{commit_sha}"


def terms(text: str) -> list[str]:
    words = re.findall(r"[a-zA-Z0-9_]+|[\u4e00-\u9fff]+", text)
    result = []
    for word in words:
        if word[0] >= "\u4e00":
            for part in ZH_FUNCTION_WORDS.split(word):
                if part and part not in {"的", "了", "是", "吗", "在", "我", "里", "和"}:
                    result.append(part)
                    if len(part) > 2:
                        result.extend(part[i : i + 2] for i in range(len(part) - 1))
        else:
            result.append(word.lower())
            parts = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", word).lower().split("_")
            if len(parts) > 1:
                result.extend(p for p in parts if p)
    return result


class Chunk(BaseModel):
    node_id: str
    start_line: int
    end_line: int


class SparseIndex(BaseModel):
    chunks: list[Chunk] = []
    lengths: list[int] = []
    postings: dict[str, list[tuple[int, int]]] = {}

    def add(self, chunk, text):
        counts = Counter(terms(text))
        for word, count in counts.items():
            self.postings.setdefault(word, []).append((len(self.chunks), count))
        self.lengths.append(sum(counts.values()))
        self.chunks.append(chunk)

    def bm25(self, query):
        total = len(self.lengths)
        avg = sum(self.lengths) / total or 1
        scores = [0.0] * total
        # Floating-point addition order must not turn tied ranks into different
        # retrieval orders under a different process hash seed.
        for word in dict.fromkeys(terms(query)):
            hits = self.postings.get(word, ())
            idf = math.log(1 + (total - len(hits) + 0.5) / (len(hits) + 0.5))
            for i, frequency in hits:
                norm = 1.2 * (0.25 + 0.75 * self.lengths[i] / avg)
                scores[i] += idf * frequency * 2.2 / (frequency + norm)
        return scores


class Hit(BaseModel):
    node: GraphNode
    score: float
    bm25: float
    cosine: float
    exact: bool
    unique: bool = False


def is_test_path(path):
    return bool(
        re.search(
            r"(?:^|/)(?:__tests__|tests?|fixtures|mocks)/|(?:^|/)test_|[._-](?:spec|test)\.",
            path,
            re.I,
        )
    )


def asks_for_tests(query):
    return bool(re.search(r"\b(?:tests?|fixtures?|mocks?|specs?)\b|测试|用例|测试桩", query, re.I))


def _rank_score(scores):
    """Normalized reciprocal rank. Equal scores tie. Absent terms cast no vote."""
    import numpy as np

    scores = np.asarray(scores)
    ordered = np.sort(-scores)
    ranks = np.searchsorted(ordered, -scores)
    return np.where(scores > 0, 11 / (11 + ranks), 0.0)


def _encode(embedder, texts):
    import numpy as np

    matrix = np.asarray(embedder.embed(texts), dtype=np.float32)
    if (
        matrix.ndim != 2
        or matrix.shape != (len(texts), embedder.dim)
        or not np.isfinite(matrix).all()
    ):
        raise ValueError("Invalid embeddings")
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    if not np.all(norms > 0):
        raise ValueError("Empty embeddings")
    return matrix / norms


class GraphIndex:
    def __init__(self, folder, metadata, graph, sparse, vectors, dense_ids, embedder):
        self.folder = folder
        self.repo_id = metadata["repo_id"]
        self.commit_sha = metadata["commit_sha"]
        self.graph = graph
        self.sparse = sparse
        self.vectors = vectors
        self.dense_ids = dense_ids
        self.embedder = embedder
        self.definitions = Counter(
            n.symbol.lower()
            for k, n in graph.nodes.items()
            if graph.kinds[k] not in {"File", "Module"}
        )
        self.test_paths = {path for path in graph.pins if is_test_path(path)}
        self.community_docs = set()
        self.root_readmes = set()
        self.specific_paths = set()
        for path in graph.pins:
            p = Path(path)
            if p.suffix.lower() in DOCS:
                if COMMUNITY_DOC.fullmatch(p.stem):
                    self.community_docs.add(path)
                elif len(p.parts) > 1:
                    self.specific_paths.add(path)
                elif re.fullmatch(r"readme(?:[._-].*)?", p.stem, re.I):
                    self.root_readmes.add(path)
            elif p.suffix.lower() in LANGUAGES:
                self.specific_paths.add(path)
        self.adjacent = defaultdict(list)
        self.file_lengths = {
            n.file_path: n.end_line for key, n in graph.nodes.items() if graph.kinds[key] == "File"
        }
        self.related_files = defaultdict(set)
        for edge in graph.edges:
            self.adjacent[edge.source_id].append((edge.target_id, edge))
            self.adjacent[edge.target_id].append((edge.source_id, edge))
            left = graph.nodes[edge.source_id].file_path
            right = graph.nodes[edge.target_id].file_path
            if left != right and edge.kind in {"DIRECT_CALLS", "IMPORTS", "DOC_MENTIONS"}:
                # Imports connect modules, even if only a member was a seed.
                self.related_files[left].add(right)
                self.related_files[right].add(left)

    def search(self, query: str, k: int = 5, *, exact: bool = True) -> list[Hit]:
        """Use exact=False only for a separate BM25 + cosine diagnostic."""
        if not self.sparse.chunks or k <= 0:
            return []
        import numpy as np

        dense = np.zeros(len(self.sparse.chunks), dtype=np.float32)
        if len(self.dense_ids):
            dense[self.dense_ids] = self.vectors @ _encode(self.embedder, [query])[0]
        sparse = self.sparse.bm25(query)
        # Raw BM25 maxima and cosines have incomparable distributions. Fuse ranks
        # and discount names with many definitions instead of granting a full point
        # for every homonym. Preserve direct lookups even in small repositories.
        fusion = _rank_score(dense) + _rank_score(sparse)
        names = {s.lower() for s in re.findall(r"[a-zA-Z_$][\w$]*", query, flags=re.ASCII)}
        testing = asks_for_tests(query)
        ranked = []
        specific_hit = False
        for i, chunk in enumerate(self.sparse.chunks):
            node = self.graph.nodes[chunk.node_id]
            name = node.symbol.lower()
            match = (
                exact
                and name in names
                and node.start_line == chunk.start_line
                and self.graph.kinds[chunk.node_id] not in {"File", "Module"}
            )
            count = self.definitions[name] if match else 0
            score = float(fusion[i]) + (1 / count if count else 0)
            if not testing and node.file_path in self.test_paths:
                score *= 0.5
            if node.file_path in self.community_docs:
                score *= 0.3
            elif node.file_path in self.specific_paths and (sparse[i] > 0 or match or dense[i] >= 0.25):
                specific_hit = True
            ranked.append((score, i, match, count == 1))
        if specific_hit and self.root_readmes and "readme" not in query.lower():
            for pos, (score, i, match, unique) in enumerate(ranked):
                if self.graph.nodes[self.sparse.chunks[i].node_id].file_path in self.root_readmes:
                    ranked[pos] = (score * 0.65, i, match, unique)
        hits = []
        for score, i, match, unique in sorted(ranked, key=lambda t: -t[0])[:k]:
            chunk = self.sparse.chunks[i]
            node = self.graph.nodes[chunk.node_id].model_copy(update=chunk.model_dump())
            hits.append(
                Hit(
                    node=node,
                    score=score,
                    bm25=sparse[i],
                    cosine=float(dense[i]),
                    exact=match,
                    unique=unique,
                )
            )
        return hits


def _chunks(root, graph):
    grouped = defaultdict(list)
    for node in graph.nodes.values():
        grouped[node.file_path].append(node)
    for path, nodes in grouped.items():
        text = read_source(root, path, graph.pins)
        if text is None:
            raise ValueError("Source changed during indexing")
        lines = text.splitlines()
        # Index each definition plus uncovered module text. A degraded file also
        # receives contiguous line chunks even if partial symbols were recovered.
        # Keep every original 40-line posting. Only subsample the dense stream.
        covered = set()
        dense_covered = set()
        implementation = not is_test_path(path)
        container = nodes[0]
        for node in nodes:
            kind = graph.kinds[node.node_id]
            if kind in {"File", "Module"}:
                container = node
                continue
            end = min(node.end_line, node.start_line + 39)
            dense = implementation and kind != "ConfigKey"
            yield node, node.start_line, end, lines, dense
            if dense:
                dense_covered.update(range(node.start_line, end + 1))
            covered.update(range(node.start_line, end + 1))
        for start in range(1, len(lines) + 1, 40):
            end = min(start + 39, len(lines))
            if graph.parse_degraded[path] or any(
                i not in covered and lines[i - 1].strip() for i in range(start, end + 1)
            ):
                # MiniLM sees a short prefix. Avoid embedding a definition again
                # when that definition already occupies the window's leading text.
                first = next((i for i in range(start, end + 1) if lines[i - 1].strip()), None)
                dense = (
                    implementation
                    and (start - 1) % 80 == 0
                    and first is not None
                    and first not in dense_covered
                )
                yield container, start, end, lines, dense


def load_index(
    index_dir: Path, repo_id: str, commit_sha: str, *, embedder: Embedder | None = None
) -> GraphIndex:
    import numpy as np

    folder = Path(index_dir) / namespace(repo_id, commit_sha)
    if folder.is_symlink() or any(
        (folder / f).is_symlink()
        for f in ("meta.json", "graph.json", "bm25.json", "vectors.npy", "dense_ids.npy")
    ):
        raise ValueError("Unsafe index path")
    meta = json.loads((folder / "meta.json").read_text())
    embedder = embedder or LocalMultilingualEmbedder()
    if meta != dict(
        repo_id=repo_id, commit_sha=commit_sha, model=embedder.model_id, dim=embedder.dim, version=2
    ):
        raise ValueError("Index identity or embedding model mismatch")
    graph = Graph.model_validate_json((folder / "graph.json").read_bytes())
    sparse = SparseIndex.model_validate_json((folder / "bm25.json").read_bytes())
    vectors = np.load(folder / "vectors.npy", mmap_mode="r", allow_pickle=False)
    dense_ids = np.load(folder / "dense_ids.npy", mmap_mode="r", allow_pickle=False)
    if (
        dense_ids.ndim != 1
        or not np.issubdtype(dense_ids.dtype, np.integer)
        or vectors.shape != (len(dense_ids), embedder.dim)
        or vectors.dtype != np.float32
        or np.any(dense_ids[1:] <= dense_ids[:-1])
        or (len(dense_ids) and (dense_ids[0] < 0 or dense_ids[-1] >= len(sparse.chunks)))
    ):
        raise ValueError("Incomplete index")
    return GraphIndex(folder, meta, graph, sparse, vectors, dense_ids, embedder)


def build_index(
    repo_root: Path,
    repo_id: str,
    commit_sha: str,
    index_dir: Path,
    *,
    embedder: Embedder | None = None,
    length_key=None,
) -> GraphIndex:
    """Accept a Git checkout or a caller-pinned exported source tree."""
    import numpy as np

    root = Path(repo_root)
    folder = Path(index_dir) / namespace(repo_id, commit_sha)
    embedder = embedder or LocalMultilingualEmbedder()
    if folder.exists():
        return load_index(index_dir, repo_id, commit_sha, embedder=embedder)
    if not root.is_dir() or root.is_symlink() or folder.resolve().is_relative_to(root.resolve()):
        raise ValueError("Use a source directory separate from the index store")
    blobs = None
    if (root / ".git").is_file() or (root / ".git/HEAD").is_file():
        head = subprocess.check_output(["git", "-C", root, "rev-parse", "HEAD"], text=True).strip()
        if head != commit_sha:
            raise ValueError("Checkout HEAD differs from requested revision")
        tree = subprocess.check_output(["git", "-C", root, "ls-tree", "-rz", commit_sha])
        blobs = {}
        for entry in tree.split(b"\0"):
            if entry:
                info, path = entry.split(b"\t", 1)
                mode, _, digest = info.split()
                if mode in (b"100644", b"100755"):
                    blobs[path.decode("utf-8", "surrogateescape")] = digest.decode()
    graph = build_graph(root, blobs)
    sparse = SparseIndex()
    batches = []
    pending = []
    dense_ids = []
    batch_size = getattr(embedder, "batch_size", 8)
    for node, start, end, lines, dense in _chunks(root, graph):
        text = (node.file_path + " " + node.symbol + "\n" + "\n".join(lines[start - 1 : end]))[
            :1600
        ]
        sparse.add(Chunk(node_id=node.node_id, start_line=start, end_line=end), text)
        if not dense:
            continue
        dense_ids.append(len(sparse.chunks) - 1)
        pending.append(text)
        if length_key is None and len(pending) == batch_size:
            batches.append(_encode(embedder, pending))
            pending = []
    if length_key is not None and pending:
        # Long repositories can save substantial ONNX padding. Restore posting order.
        order = sorted(range(len(pending)), key=lambda i: length_key(pending[i]))
        for offset in range(0, len(order), batch_size):
            batches.append(
                _encode(embedder, [pending[i] for i in order[offset : offset + batch_size]])
            )
    elif pending:
        batches.append(_encode(embedder, pending))
    vectors = np.concatenate(batches) if batches else np.empty((0, embedder.dim), dtype=np.float32)
    if length_key is not None and pending:
        vectors = vectors[np.argsort(order)]
    meta = dict(
        repo_id=repo_id, commit_sha=commit_sha, model=embedder.model_id, dim=embedder.dim, version=2
    )
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as stage:
        tmp = Path(stage)
        (tmp / "meta.json").write_text(json.dumps(meta))
        (tmp / "graph.json").write_text(graph.model_dump_json())
        (tmp / "bm25.json").write_text(sparse.model_dump_json())
        np.save(tmp / "vectors.npy", vectors, allow_pickle=False)
        np.save(tmp / "dense_ids.npy", np.asarray(dense_ids, dtype=np.int64), allow_pickle=False)
        try:
            tmp.rename(folder)
        except OSError:
            if not folder.is_dir():
                raise
    return load_index(index_dir, repo_id, commit_sha, embedder=embedder)

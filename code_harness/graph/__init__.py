"""One immutable index per pinned checkout.

Use tree-sitter with tree-sitter-python, tree-sitter-typescript, tree-sitter-javascript,
tree-sitter-go and tree-sitter-rust for full parsing. Inspect index.graph.parse_degraded
for fallback files. LOCAL_EMBEDDING_DIR overrides the staged multilingual MiniLM directory.

For the Web adapter, use data/cloned_repos/<namespace(repo_id, commit_sha)> as
repo_root and data/indices as index_dir. Batch callers can supply separate roots.
"""

from .store import GraphIndex, Hit, build_index, load_index, namespace

__all__ = ["GraphIndex", "Hit", "build_index", "load_index", "namespace"]

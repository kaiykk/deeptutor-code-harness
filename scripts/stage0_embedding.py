"""Pinned public ONNX files. Run each model in a new process for peak RSS."""
from pathlib import Path
import json
import os
import resource
import subprocess
import sys
import time

CACHE = Path(__file__).resolve().parents[1] / ".cache/s0"
MULTILINGUAL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MODELS = {
    MULTILINGUAL: ("multilingual-minilm", "Qdrant/paraphrase-multilingual-MiniLM-L12-v2-onnx-Q",
                   "faf4aa4225822f3bc6376869cb1164e8e3feedd0", "", ["model_optimized.onnx"]),
    "BAAI/bge-m3": ("m3", "BAAI/bge-m3", "5617a9f61b028005a4858fdac845db406aefb181",
                    "onnx/", ["model.onnx_data", "model.onnx", "Constant_7_attr__value"]),
    "BAAI/bge-small-en-v1.5": ("small", "Qdrant/bge-small-en-v1.5-onnx-Q",
                              "aa8f8b060edb00e03bfdd08813a2949946c8ba55",
                              "", ["model_optimized.onnx", "vocab.txt"]),
}
SNIPPETS = [
    "def double(x): return x * 2",
    "export const square = (n: number) => n * n;",
    "fn main() { println!(\"ok\"); }",
    "func add(a, b int) int { return a + b }",
    "const unique = xs => [...new Set(xs)];",
    "def greet(name): return f'Hello {name}'",
    "class Queue: pass",
    "SELECT name FROM users ORDER BY name",
    "async function fetchStatus() { return 200; }",
    "def last(xs): return xs[-1]",
]


def prepare(name):
    folder, repo, revision, prefix, files = MODELS[name]
    path = CACHE / folder
    path.mkdir(parents=True, exist_ok=True)
    for file in files + ["tokenizer.json", "config.json", "tokenizer_config.json", "special_tokens_map.json"]:
        if not (path / file).exists():
            part = path / (file + ".part")
            subprocess.run(["curl", "-qfsL", "--retry", "3", "-o", part,
                            f"https://huggingface.co/{repo}/resolve/{revision}/{prefix}{file}"], check=True)
            part.replace(path / file)
    return path


def load(name, path):
    os.environ["HF_HUB_OFFLINE"] = "1"
    import numpy as np
    if name in (MULTILINGUAL, "BAAI/bge-small-en-v1.5"):
        from fastembed import TextEmbedding
        model = TextEmbedding(model_name=name, specific_model_path=str(path), threads=4,
                              providers=["CPUExecutionProvider"], local_files_only=True)
        return lambda texts: np.stack(list(model.embed(texts, batch_size=64)))

    import onnxruntime as ort
    from tokenizers import Tokenizer
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    session = ort.InferenceSession(str(path / "model.onnx"), options, providers=["CPUExecutionProvider"])
    tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
    tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
    tokenizer.enable_truncation(max_length=8192)

    def encode(texts):
        tokens = tokenizer.encode_batch(texts)
        inputs = {"input_ids": np.array([t.ids for t in tokens], dtype=np.int64),
                  "attention_mask": np.array([t.attention_mask for t in tokens], dtype=np.int64)}
        dense = session.run(["sentence_embedding"], inputs)[0]
        return dense / np.linalg.norm(dense, axis=1, keepdims=True)
    return encode


def benchmark(name):
    path = prepare(name)
    start = time.perf_counter()
    embed = load(name, path)
    ready = time.perf_counter()
    vectors = embed(SNIPPETS)
    end = time.perf_counter()
    import numpy as np
    if (vectors.shape != (10, 1024 if name == "BAAI/bge-m3" else 384)
            or not np.isfinite(vectors).all() or np.any(np.linalg.norm(vectors, axis=1) == 0)):
        raise ValueError("invalid embeddings")
    probes = embed(["如何读取配置文件？", "def load_config(path): return read_file(path)"])
    if (probes.shape != (2, vectors.shape[1]) or not np.isfinite(probes).all()
            or np.any(np.linalg.norm(probes, axis=1) == 0)):
        raise ValueError("invalid multilingual probes")
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return dict(model=name, probe_shape=list(probes.shape), revision=MODELS[name][2], shape=list(vectors.shape),
                files_bytes=sum(f.stat().st_size for f in path.iterdir() if f.is_file()),
                cold_load_s=round(ready-start, 4), encode_10_s=round(end-ready, 4),
                peak_rss_mib=round(peak / (2**20 if sys.platform == "darwin" else 1024), 2))


if __name__ == "__main__":
    os.environ["HF_HUB_OFFLINE"] = "1"
    print(json.dumps(benchmark(sys.argv[1])))

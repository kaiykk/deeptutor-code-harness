"""Optional offline probe using the unified Python environment and cached M3 weights.

The chat provider is a deterministic protocol stub. This is never benchmark evidence.
"""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys

from eval_suite.b0_deeptutor import native_b0
from eval_suite.evolution.proposer import HarnessPolicy
from eval_suite.runner import Request
from eval_suite.scoring.judges import Sampling


def reply(**body):
    from openai.types.chat import ChatCompletion, ChatCompletionChunk

    assert body["temperature"] == 0 and body["top_p"] == 1 and body["seed"] == 42
    meta = dict(
        id="test",
        created=0,
        model=body["model"],
        usage=dict(prompt_tokens=20, completion_tokens=3, total_tokens=23),
    )
    message = dict(role="assistant", content="Double the input. double.py:L1-L1#double")
    if body.get("stream"):
        return [
            ChatCompletionChunk(
                **meta,
                object="chat.completion.chunk",
                choices=[dict(index=0, delta=message, finish_reason="stop")],
            )
        ]
    return ChatCompletion(
        **meta, object="chat.completion", choices=[dict(index=0, message=message, finish_reason="stop")]
    )


def probe(model_dir):
    client = SimpleNamespace(
        base_url="https://api.deepseek.com", chat=SimpleNamespace(completions=SimpleNamespace(create=reply))
    )
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "double.py").write_text("def double(x): return x * 2\n")
        (root / "square.ts").write_text("export const square = (n: number) => n * n;\n")
        with native_b0(
            root, ["double.py", "square.ts"], Sampling(), client, model_dir, lambda _: 0.0
        ) as kb:
            assert kb.audit["loaded"] == 2
            answer = kb(
                Request("local/probe", "0" * 40, "What does double(x) return?", Sampling(), HarnessPolicy())
            )
            assert answer.text.startswith("Double the input.")
            assert any("x * 2" in t for t in answer.contexts)
            print("OFFLINE provider stub, native ingestion and retrieval:", kb.audit)


if __name__ == "__main__":
    probe(Path(sys.argv[1]))

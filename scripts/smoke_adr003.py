"""Run one synthetic example. No dotenv, request bodies or exception text in evidence."""
import asyncio
import contextlib
from importlib.metadata import version
import json
import logging
import math
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

from stage0_embedding import MODELS, SNIPPETS, load, prepare

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts/stage0/adr003_smoke.json"


def evaluate(report):
    from deepeval.metrics import AnswerRelevancyMetric
    from deepeval.models import DeepEvalBaseLLM
    from deepeval.test_case import LLMTestCase
    from openai import OpenAI
    from pydantic import ValidationError
    from ragas.embeddings.base import BaseRagasEmbedding
    from ragas.llms.base import InstructorBaseRagasLLM
    from ragas.metrics.collections import AnswerRelevancy

    report["imports"] = {pkg: version(pkg) for pkg in
                         ("ragas", "deepeval", "openai", "fastembed", "onnxruntime")}
    model = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
    selected = os.getenv("LOCAL_EMBEDDING_MODEL", "BAAI/bge-m3")

    def call(prompt, schema=None):
        options = {}
        if schema:
            prompt += "\nReturn only JSON matching this schema:\n" + json.dumps(schema.model_json_schema())
            options["response_format"] = {"type": "json_object"}
        for attempt in range(2):
            response = client.chat.completions.create(
                model=model, temperature=0, top_p=1, max_tokens=512,
                messages=[{"role": "user", "content": prompt}], **options)
            usage = response.usage
            counts = {"prompt_tokens": usage.prompt_tokens, "completion_tokens": usage.completion_tokens}
            if any(type(v) is not int or v <= 0 for v in counts.values()):
                raise ValueError("missing usage")
            report["usage"].append(counts)
            text = response.choices[0].message.content
            if not text or response.choices[0].finish_reason != "stop":
                raise ValueError("empty or incomplete output")
            if schema is None:
                return text
            try:
                return schema.model_validate_json(text)
            except ValidationError:
                if attempt:
                    raise
                prompt += "\nCorrect the format and include every required field."

    class RagasJudge(InstructorBaseRagasLLM):
        def generate(self, prompt, response_model):
            return call(prompt, response_model)

        async def agenerate(self, prompt, response_model):
            return await asyncio.to_thread(self.generate, prompt, response_model)

    class Local(BaseRagasEmbedding):
        def embed_text(self, text, **kwargs):
            return encode([text])[0].tolist()

        async def aembed_text(self, text, **kwargs):
            return self.embed_text(text)

    class DeepEvalJudge(DeepEvalBaseLLM):
        def load_model(self):
            return self

        def get_model_name(self):
            return model

        def generate(self, prompt, schema=None, **kwargs):
            return call(prompt, schema)

        async def a_generate(self, prompt, schema=None, **kwargs):
            return await asyncio.to_thread(self.generate, prompt, schema)

    ragas = AnswerRelevancy(llm=RagasJudge(), embeddings=Local(), strictness=1)
    deepeval = AnswerRelevancyMetric(model=DeepEvalJudge(), include_reason=False, async_mode=False)
    report["metric_constructors"] = "PASSED"
    if not os.getenv("DEEPSEEK_API_KEY"):
        report["deepseek_live_smoke"] = "PENDING_USER_LOCAL_ENV_KEY"
        return

    base = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
    if base not in ("https://api.deepseek.com", "https://api.deepseek.com/v1"):
        raise ValueError("unexpected endpoint")
    encode = load(selected, prepare(selected))
    question = "What does double(x) return?"
    report["usage"] = []
    with OpenAI(api_key=lambda: os.environ["DEEPSEEK_API_KEY"], base_url=base,
                timeout=60, max_retries=1) as client:
        report["step"] = "chat"
        answer = call(f"{SNIPPETS[0]}\n{question} Answer in one sentence.")
        report["step"] = "ragas"
        score = asyncio.run(ragas.ascore(user_input=question, response=answer))
        report["ragas_answer_relevancy"] = float(score.value)
        report["step"] = "deepeval"
        case = LLMTestCase(input=question, actual_output=answer)
        report["deepeval_answer_relevancy"] = float(deepeval.measure(case, _show_indicator=False))
        if not all(math.isfinite(report[k]) for k in ("ragas_answer_relevancy", "deepeval_answer_relevancy")):
            raise ValueError("nonfinite metric")
    report.pop("step")
    report["deepseek_live_smoke"] = "PASSED"


def main():
    report = {"machine": platform.machine(), "python": platform.python_version(),
              "runtime": "ONNX CPU, 4 threads", "embeddings": [], "deepseek_live_smoke": "NOT_RUN"}
    os.environ.update(DEEPEVAL_DISABLE_DOTENV="1", DEEPEVAL_TELEMETRY_OPT_OUT="1",
                      RAGAS_DO_NOT_TRACK="true", PYTHON_DOTENV_DISABLED="1")
    logging.disable(logging.CRITICAL)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
            for name in MODELS:
                result = subprocess.run([sys.executable, ROOT / "scripts/stage0_embedding.py", name],
                                        env={"HOME": tmp, "PATH": os.environ["PATH"]},
                                        capture_output=True, check=True)
                report["embeddings"].append(json.loads(result.stdout))
            with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
                evaluate(report)
    except Exception as exc:
        report["error_type"] = type(exc).__name__
        if "step" in report:
            report["deepseek_live_smoke"] = "FAILED"
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(report["deepseek_live_smoke"], OUT)
    return int("error_type" in report)


if __name__ == "__main__":
    raise SystemExit(main())

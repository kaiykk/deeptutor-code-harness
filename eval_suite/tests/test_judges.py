"""No provider, model download or dataset access."""

from types import SimpleNamespace as NS

import pytest

from eval_suite.scoring.judges import DeepSeekJSON, KeyPoints, Sampling, wrap_metrics


def test_schema_retry_metering_and_fixed_sampling():
    calls, usage = [], []

    def create(**options):
        calls.append(options)
        reply = '{"covered": [true, false]}' if len(calls) == 2 else '{"covered": ["no"]}'
        return NS(
            choices=[NS(message=NS(content=reply), finish_reason="stop")],
            usage=NS(prompt_tokens=10, completion_tokens=8),
        )

    client = NS(base_url="https://api.deepseek.com/v1/", chat=NS(completions=NS(create=create)))
    call = DeepSeekJSON(client, Sampling(seed=13), usage.append)
    assert call("task", KeyPoints).covered == [True, False]
    assert len(usage) == 2
    assert all(
        c["temperature"] == 0
        and c["top_p"] == 1
        and c["seed"] == 13
        and c["response_format"]["type"] == "json_object"
        for c in calls
    )
    with pytest.raises(ValueError, match="after retry"):
        call("invalid", KeyPoints)
    assert len(usage) == 4
    with pytest.raises(ValueError, match="endpoint"):
        DeepSeekJSON(NS(base_url="https://invalid.example"), Sampling(), usage.append)


def test_unified_frameworks_with_schema_stub(monkeypatch, tmp_path):
    """Run the locked framework implementations when installed in the unified env."""
    import importlib.util

    if not all(importlib.util.find_spec(name) for name in ("deepeval", "ragas")):
        pytest.skip("requires Stage 0 unified environment")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    import numpy as np

    class Call:
        sampling = Sampling()

        def __call__(self, prompt, schema):
            claim = dict(statement="Double", verdict=1, reason="supported")
            payload = {
                "KeyPoints": {"covered": [True, False]},
                "AnswerRelevanceOutput": dict(question="What?", noncommittal=0),
                "StatementGeneratorOutput": dict(statements=["Double"]),
                "NLIStatementOutput": dict(statements=[claim]),
                "ContextPrecisionOutput": dict(verdict=1, reason="supported"),
                "ContextRecallOutput": dict(
                    classifications=[dict(statement="Double", reason="ok", attributed=1)]
                ),
                "TaskAndOutcome": dict(task="What?", outcome="Double"),
                "TaskCompletionVerdict": dict(verdict=1.0, reason="ok"),
            }
            return schema.model_validate(payload[schema.__name__])

    judge = wrap_metrics(Call(), lambda texts: np.ones((len(texts), 3)))
    result = judge(
        NS(query="What?", reference_answer="Double", required_key_points=["one", "two"]),
        NS(text="Double", contexts=["Double"], tools=["read"], expected_tools=["read"]),
    )
    assert result.key_point_coverage == 0.5 and result.ragas_faithfulness == 1
    assert set(result.diagnostics) == {
        "answer_relevancy",
        "context_precision",
        "context_recall",
        "task_completion",
        "tool_correctness",
    }
    assert all(x == pytest.approx(1) for x in result.diagnostics.values())


@pytest.mark.parametrize("body,ok", [
    ('  {"key_point_coverage": 0.5, "ragas_faithfulness": 1}  \n', True),
    ('```JSON\r\n{"key_point_coverage": 0.5, "ragas_faithfulness": 1}\r\n```  ', True),
    ('```\n{"key_point_coverage": 0.5, "ragas_faithfulness": 1}\n```', True),
    ('```json\n{"key_point_coverage": 1.01, "ragas_faithfulness": 1}\n```', False),
    ('```json\n{"key_point_coverage": 0.5, "ragas_faithfulness": 1}\n``` extra', False),
    ('{"key_point_coverage": "0.5", "ragas_faithfulness": 1}', False),
    ('{}', False),
])
def test_metered_json_envelope(body, ok):
    from eval_suite.scoring.judges import JudgeParseError, Judgment

    usage = []
    result = NS(choices=[NS(message=NS(content=body), finish_reason="stop")],
                usage=NS(prompt_tokens=10, completion_tokens=8))
    client = NS(base_url="https://api.deepseek.com", chat=NS(completions=NS(create=lambda **kw: result)))
    call = DeepSeekJSON(client, Sampling(), usage.append, retry=False)
    if ok:
        assert call("question", Judgment).key_point_coverage == 0.5
    else:
        with pytest.raises(JudgeParseError):
            call("question", Judgment)
    assert usage == [result.usage]

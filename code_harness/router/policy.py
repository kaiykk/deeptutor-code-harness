"""Strict and serializable tuning surface for retrieval-only proposals."""

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class HarnessPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False, strict=True)
    version: str = Field(default="v1", min_length=1, max_length=64)
    min_confidence: float = Field(default=0.7, ge=0, le=1)
    evidence_threshold: float = Field(default=0.45, ge=0, le=1)
    max_hops: int = Field(default=2, ge=1, le=3)
    prefer_exact_symbol: bool = False
    max_tool_steps: int = Field(default=3, ge=0, le=5)
    import_weight: float = Field(default=0.75, ge=0, le=1)
    event_weight: float = Field(default=0.65, ge=0, le=1)
    fast_k: int = Field(default=3, ge=1, le=6)
    deep_k: int = Field(default=12, ge=4, le=24)
    sop_hints: str = "Prefer implementation over documentation. Cite both sides of conflicts."

    @classmethod
    def load(cls, path: Path):
        path = Path(path)
        if path.suffix.lower() in {".yml", ".yaml"}:
            import yaml

            return cls.model_validate(yaml.safe_load(path.read_text()))
        return cls.model_validate_json(path.read_bytes())


class Intent(BaseModel):
    route_type: Literal["FAST_SINGLE_HOP", "DEEP_MULTI_HOP", "CONFLICT_AUDIT", "OUT_OF_SCOPE"]
    confidence: float
    rationale: str


def classify_query(query: str) -> Intent:
    patterns = [
        (
            "OUT_OF_SCOPE",
            r"out.of.scope|non.?existent|not implemented|虚构|不存在的|超出范围",
            "explicit unsupported request",
        ),
        (
            "CONFLICT_AUDIT",
            r"conflict|outdated|discrepanc|mismatch|contradict|versus|\bvs\b|inconsistent|冲突|差异|不一致|过时|对照"
            r"|(?:旧版?|此前|之前|过去|曾经|原先|原来).{0,100}(?:现在|如今|当前|新版|依然|仍然|还会)"
            r"|\b(?:old|previously|formerly|used to|legacy)\b.{0,100}\b(?:now|today|current|still)\b",
            "compare documentation and source",
        ),
        (
            "DEEP_MULTI_HOP",
            r"\b(how|trace|chain|pipeline|workflow|architecture|flow|across|interact|multi.hop)\b"
            r"|hook|middleware|lifecycle|fallback|propagat|dispatch|handoff|callback|exception"
            r"|调用链|跨文件|流程|架构|如何|机制|多跳|链路|触发|钩子|交给|传递|捕获|抛[^。]*错"
            r"|异常|队列[^。]*满|先后|顺序|之前[^。]*之后|分别[^。]*处理|裁剪|回退|降级|回调|中间件"
            r"|生命周期|[？?][^？?]*[？?]",
            "follow dependencies",
        ),
    ]
    for route, pattern, reason in patterns:
        if re.search(pattern, query, re.I):
            return Intent(route_type=route, confidence=0.9, rationale=reason)
    return Intent(route_type="FAST_SINGLE_HOP", confidence=0.75, rationale="local lookup")

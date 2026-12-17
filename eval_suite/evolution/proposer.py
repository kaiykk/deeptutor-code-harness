"""Dev-only, versioned policy edits. No code generation or filesystem writes."""

from dataclasses import dataclass
from hashlib import sha256
import json

from pydantic import BaseModel, ConfigDict, Field
from .taxonomy import attribute


class HarnessPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    version: int = Field(default=0, ge=0)
    fast_min_confidence: float = Field(default=0.70, ge=0, le=1)
    prefer_exact_symbol: bool = False
    graph_hops: int = Field(default=2, ge=1, le=3)
    evidence_threshold: float = Field(default=0.45, ge=0.30, le=0.70)
    deep_k: int = Field(default=12, ge=8, le=20)
    max_tool_steps: int = Field(default=3, ge=1, le=5)
    sop: tuple[str, ...] = ()


@dataclass(frozen=True)
class Candidate:
    id: str
    round: int
    policy: HarnessPolicy
    config_diff: str


ACTIONS = {
    "ROUTER_UNDER_TRIGGER": "Escalate uncertain single-hop answers before drafting.",
    "ROUTER_OVER_TRIGGER": "Check unique exact symbol matches before graph expansion.",
    "GRAPH_HOP_MISSING": "Follow cross-file registration edges within the hop budget.",
    "SYMBOL_DISAMBIGUATION_ERR": "Resolve exports and prefer implementation over conflicting prose.",
    "CITATION_HALLUCINATION": "Recheck every claimed span and omit unsupported claims.",
    "FALSE_ABSTENTION_OR_OVERCONFIDENCE": "Search a second scope before deciding evidence sufficiency.",
}
FOLLOW_UPS = {
    "ROUTER_UNDER_TRIGGER": (
        "Escalate queries spanning multiple modules.",
        "Escalate when a direct hit has unresolved imports.",
    ),
    "ROUTER_OVER_TRIGGER": (
        "Stop expansion after a complete definition hit.",
        "Prefer a direct configuration lookup for default values.",
    ),
    "GRAPH_HOP_MISSING": (
        "Check the caller as well as the definition.",
        "Look for event consumers when direct calls end.",
    ),
    "SYMBOL_DISAMBIGUATION_ERR": (
        "Check the importing module before selecting a namesake.",
        "Compare the exported name with its defining package.",
    ),
    "CITATION_HALLUCINATION": (
        "Quote only symbols visible in the selected range.",
        "Check each cited path against the source inventory.",
    ),
    "FALSE_ABSTENTION_OR_OVERCONFIDENCE": (
        "Check documented aliases before abstaining.",
        "Require an implementation hit for a proposed flag.",
    ),
}


def propose(current: HarnessPolicy, dev, round_number: int, tagger=None, *, tried=()):
    counts, tagged = attribute(dev, tagger)
    # Rotate the dominant failure after a rejected change, without consuming
    # Holdout scores or any free text from a judge in a policy.
    ranked = sorted(
        (code for code, n in counts.model_dump().items() if n), key=lambda code: -getattr(counts, code)
    )
    if not ranked:
        raise ValueError("no attributable Dev failures to repair")
    actions = {c: (ACTIONS[c], *FOLLOW_UPS[c]) for c in ranked}
    options = (
        (c, actions[c][i])
        for i in range(3)
        for c in ranked
        if actions[c][i] not in current.sop and actions[c][i] not in tried
    )
    selection = next(options, None)
    if selection is None:
        raise ValueError("no new Dev-supported policy change")
    code, action = selection
    edits = {"sop": (*current.sop, action)}
    if code == "ROUTER_UNDER_TRIGGER":
        edits["fast_min_confidence"] = min(1.0, round(current.fast_min_confidence + 0.05, 2))
    elif code == "ROUTER_OVER_TRIGGER":
        edits["prefer_exact_symbol"] = True
        edits["fast_min_confidence"] = max(0.0, round(current.fast_min_confidence - 0.05, 2))
    elif code == "GRAPH_HOP_MISSING":
        edits["graph_hops"] = min(3, current.graph_hops + 1)
        edits["deep_k"] = min(20, current.deep_k + 4)
    elif code == "FALSE_ABSTENTION_OR_OVERCONFIDENCE":
        edits["evidence_threshold"] = max(0.30, round(current.evidence_threshold - 0.05, 2))
    if code in {"ROUTER_UNDER_TRIGGER", "FALSE_ABSTENTION_OR_OVERCONFIDENCE"}:
        edits["max_tool_steps"] = min(5, current.max_tool_steps + 1)
    policy = HarnessPolicy(**(current.model_dump() | edits | {"version": current.version + 1}))
    diff = json.dumps(
        {"cause": code, "before": current.model_dump(), "after": policy.model_dump()}, sort_keys=True
    )
    return (
        Candidate(f"r{round_number}-{sha256(diff.encode()).hexdigest()[:12]}", round_number, policy, diff),
        counts,
        tagged,
    )

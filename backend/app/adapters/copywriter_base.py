"""Copywriter adapter protocol, domain payload, and compliance helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


SENSITIVE_REPLACEMENTS: dict[str, str] = {
    "翻墙": "海外开发者通道",
    "梯子": "跨境加速节点",
    "科学上网": "合规海外网络通道",
    "免翻": "直连即用",
    "外网": "海外官方生态",
    "代充官方账号": "API 开发者额度配置",
}


@dataclass(slots=True)
class DraftGenerationInput:
    """Structured confirmed facts + competitor context passed to a copywriter."""

    model_name: str
    category: str
    supported_features: str
    billing_unit: str
    price_tiers: str
    usage_limits: str
    delivery_method: str
    after_sales_policy: str
    model_aliases: list[str] = field(default_factory=list)
    top_keywords: list[str] = field(default_factory=list)
    selling_points: list[str] = field(default_factory=list)
    price_band_summary: str = ""
    cover_suggestions: list[str] = field(default_factory=list)
    competitor_titles: list[str] = field(default_factory=list)
    playbook_rules: list[str] = field(default_factory=list)
    trial_winners: list[str] = field(default_factory=list)
    trial_weak: list[str] = field(default_factory=list)
    angle_hint: str = ""
    marketing_only: bool = False
    allowed_titles: tuple[str, ...] = ()
    allowed_selling_points: tuple[str, ...] = ()


@dataclass(slots=True)
class GeneratedDraftResult:
    """Generated listing copy before persistence."""

    title: str
    price_display: str
    body: str
    selling_points: list[str]
    cover_layout_notes: str
    generator_source: str
    compliance_warnings: list[str] = field(default_factory=list)


def scan_and_sanitize_sensitive_words(text: str) -> tuple[str, list[str]]:
    """Replace known Xianyu-sensitive words and return detected terms."""
    warnings: list[str] = []
    sanitized = text
    for bad_term, safe_term in SENSITIVE_REPLACEMENTS.items():
        if bad_term in sanitized:
            warnings.append(f"已自动替换敏感词「{bad_term}」→「{safe_term}」")
            sanitized = sanitized.replace(bad_term, safe_term)
    return sanitized, warnings


class CopywriterAdapter(Protocol):
    """Protocol for AI or local template listing draft generation."""

    def generate(self, payload: DraftGenerationInput) -> GeneratedDraftResult:
        """Generate a compliant, editable listing draft."""
        ...

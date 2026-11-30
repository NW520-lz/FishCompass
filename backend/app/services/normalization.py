"""Sample normalization, within-batch deduplication, and deterministic batch fingerprinting."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from decimal import Decimal
from unicodedata import normalize

from app.adapters.collector_base import NormalizedSample


def legacy_price_to_fen(price: float | None) -> int | None:
    if price is None:
        return None
    return int((Decimal(str(price)) * 100).quantize(Decimal("1")))


def normalize_term(term: str) -> str:
    return " ".join(normalize("NFKC", term).casefold().split())


def deduplicate_samples(
    samples: list[NormalizedSample], *, prefer_details: bool = False
) -> list[NormalizedSample]:
    """Deduplicate a batch, selecting a whole source record for v1 observations."""
    by_id: dict[str, NormalizedSample] = {}
    for sample in samples:
        existing = by_id.get(sample.item_id)
        if existing is None:
            by_id[sample.item_id] = replace(sample, matched_keywords=list(sample.matched_keywords))
            continue

        seen_kw = {k.lower() for k in existing.matched_keywords}
        keywords = existing.matched_keywords + [
            kw for kw in sample.matched_keywords if kw.lower() not in seen_kw
        ]
        if prefer_details:
            sample_priority = (sample.detail_source, sample.observed_at)
            existing_priority = (existing.detail_source, existing.observed_at)
            preferred = sample if sample_priority > existing_priority else existing
            by_id[sample.item_id] = replace(preferred, matched_keywords=keywords)
            continue

        existing.matched_keywords = keywords
        for attr in ("seller_id", "seller_name", "price", "want_count", "view_count"):
            if getattr(existing, attr) is None:
                setattr(existing, attr, getattr(sample, attr))
        existing.observed_at = max(existing.observed_at, sample.observed_at)
        existing.is_demo = existing.is_demo or sample.is_demo

    return list(by_id.values())


def compute_batch_fingerprint(
    *,
    source: str,
    is_demo: bool,
    deduped_samples: list[NormalizedSample],
    metadata: dict | None = None,
) -> str:
    """Compute a deterministic SHA-256 fingerprint for idempotent batch detection."""
    canonical_rows = []
    for sample in sorted(deduped_samples, key=lambda row: row.item_id):
        row = {
            "item_id": sample.item_id,
            "title": sample.title,
            "url": sample.url,
            "seller_id": sample.seller_id,
            "seller_name": sample.seller_name,
            "price": sample.price,
            "want_count": sample.want_count,
            "view_count": sample.view_count,
            "observed_at": sample.observed_at,
            "matched_keywords": sorted(k.lower() for k in sample.matched_keywords),
        }
        if metadata is not None:
            row["price_fen"] = sample.price_fen
            row["description"] = sample.description
            row["cover_url"] = sample.cover_url
        canonical_rows.append(row)

    batch = {"source": source, "is_demo": is_demo, "rows": canonical_rows}
    if metadata is not None:
        batch["metadata"] = metadata
    payload = json.dumps(batch, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()

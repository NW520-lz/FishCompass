"""Sample normalization, within-batch deduplication, and deterministic batch fingerprinting."""

from __future__ import annotations

import hashlib
import json

from app.adapters.collector_base import NormalizedSample


def deduplicate_samples(samples: list[NormalizedSample]) -> list[NormalizedSample]:
    """Merge duplicate item_id rows inside one batch while preserving non-null fields and 0 values."""
    by_id: dict[str, NormalizedSample] = {}
    for sample in samples:
        existing = by_id.get(sample.item_id)
        if existing is None:
            by_id[sample.item_id] = NormalizedSample(
                item_id=sample.item_id,
                title=sample.title,
                url=sample.url,
                seller_id=sample.seller_id,
                seller_name=sample.seller_name,
                price=sample.price,
                want_count=sample.want_count,
                view_count=sample.view_count,
                source=sample.source,
                observed_at=sample.observed_at,
                matched_keywords=list(sample.matched_keywords),
                is_demo=sample.is_demo,
            )
            continue

        # Merge matched keywords without losing case or order
        seen_kw = {k.lower() for k in existing.matched_keywords}
        for kw in sample.matched_keywords:
            if kw.lower() not in seen_kw:
                seen_kw.add(kw.lower())
                existing.matched_keywords.append(kw)

        # Prefer non-None values; keep 0 as valid non-None
        if existing.seller_id is None and sample.seller_id is not None:
            existing.seller_id = sample.seller_id
        if existing.seller_name is None and sample.seller_name is not None:
            existing.seller_name = sample.seller_name
        if existing.price is None and sample.price is not None:
            existing.price = sample.price
        if existing.want_count is None and sample.want_count is not None:
            existing.want_count = sample.want_count
        if existing.view_count is None and sample.view_count is not None:
            existing.view_count = sample.view_count
        if sample.observed_at and sample.observed_at > existing.observed_at:
            existing.observed_at = sample.observed_at
        existing.is_demo = existing.is_demo or sample.is_demo

    return list(by_id.values())


def compute_batch_fingerprint(
    *,
    source: str,
    is_demo: bool,
    deduped_samples: list[NormalizedSample],
) -> str:
    """Compute a deterministic SHA-256 fingerprint for idempotent batch detection."""
    canonical_rows = sorted(
        (
            {
                "item_id": s.item_id,
                "title": s.title,
                "url": s.url,
                "seller_id": s.seller_id,
                "seller_name": s.seller_name,
                "price": s.price,
                "want_count": s.want_count,
                "view_count": s.view_count,
                "observed_at": s.observed_at,
                "matched_keywords": sorted(k.lower() for k in s.matched_keywords),
            }
            for s in deduped_samples
        ),
        key=lambda row: row["item_id"],
    )
    payload = json.dumps(
        {
            "source": source,
            "is_demo": is_demo,
            "rows": canonical_rows,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()

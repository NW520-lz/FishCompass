"""Pydantic request and response schemas for FishCompass."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal
from pydantic import BaseModel, Field, StringConstraints, field_validator


OfferText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
DraftText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
ResourceId = Annotated[str, StringConstraints(min_length=1, max_length=64)]


class ModelOfferV1(BaseModel):
    capabilities: list[OfferText] = Field(default_factory=list, max_length=50)
    price_fen: int | None = Field(default=None, strict=True, ge=0)
    billing_unit: OfferText = ""
    delivery_method: OfferText = ""
    usage_limits: OfferText = ""
    after_sales: OfferText = ""
    publication_requirements_confirmed: bool = False


class DraftGenerateV1(BaseModel):
    offer_revision_id: ResourceId
    evidence_run_id: ResourceId | None = None
    angle: OfferText = ""


class DraftRevisionCreateV1(BaseModel):
    base_revision_id: ResourceId
    title: DraftText
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100000)]
    selling_points: list[DraftText] = Field(max_length=50)


class ProductObservationOut(BaseModel):
    id: int
    run_id: int
    item_id: str
    title: str
    url: str
    seller_id: str | None = None
    seller_name: str | None = None
    price: float | None = None
    want_count: int | None = None
    view_count: int | None = None
    source: str
    is_demo: bool
    matched_keywords: list[str]
    observed_at: str


class ProductSummaryOut(BaseModel):
    item_id: str
    latest_title: str
    latest_url: str
    latest_seller_id: str | None = None
    latest_seller_name: str | None = None
    latest_price: float | None = None
    latest_want_count: int | None = None
    latest_view_count: int | None = None
    latest_source: str
    is_demo: bool
    first_observed_at: str
    last_observed_at: str
    observation_count: int
    matched_keywords: list[str] = Field(default_factory=list)


class CollectionRunOut(BaseModel):
    id: int
    trigger_type: str
    source: str
    is_demo: bool
    status: str
    started_at: str
    finished_at: str
    total_received: int
    unique_items_count: int
    new_observations_count: int
    error_message: str | None = None


class ImportResultOut(BaseModel):
    run: CollectionRunOut | None = None
    duplicate_skipped: bool = False
    total_received: int
    unique_items_count: int
    new_observations_count: int
    message: str


class JsonImportRequest(BaseModel):
    items: list[dict]
    source: str = "json_import"
    is_demo: bool = False


Dataset = Literal["market", "demo"]


class CaptureRunV1(BaseModel):
    id: str
    dataset: Dataset
    source_name: str
    observed_at: str
    covered_keywords: list[str]
    coverage_complete: bool
    failed_keywords: list[str] = Field(default_factory=list)
    status: Literal["running", "succeeded", "partial", "failed", "interrupted"]
    observation_count: int
    started_at: str
    finished_at: str | None = None


class OpportunityEntryV1(BaseModel):
    model_id: str
    name: str
    category: Literal["llm", "video_generation", "other"]
    integration_status: Literal["connected", "not_connected"]
    sample_item_count: int
    valid_sample_count: int
    seller_count: int
    want_total: int | None
    mean_want_count: float | None
    price_range_fen: tuple[int, int] | None
    reason_codes: list[Literal["no_batch", "no_match", "insufficient_samples", "low_demand"]]


class OpportunityBoardV1(BaseModel):
    run: CaptureRunV1 | None
    latest_attempt: CaptureRunV1 | None
    data_status: Literal["current", "stale", "empty"]
    ranked: list[OpportunityEntryV1]
    watching: list[OpportunityEntryV1]


class ObservationV1(BaseModel):
    id: str
    run_id: str
    item_id: str
    title: str
    listing_url: str
    dataset: Dataset
    source_name: str
    seller_id: str | None
    price_fen: int | None
    want_count: int | None
    view_count: int | None
    description: str | None
    cover_url: str | None
    observed_at: str


class ModelBase(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: Literal["llm", "video", "other"] = "llm"
    aliases: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    is_integrated: bool = False
    monitoring_enabled: bool = False
    supported_features: str = ""
    billing_unit: str = ""
    price_tiers: str = ""
    usage_limits: str = ""
    delivery_method: str = ""
    after_sales_policy: str = ""
    category_permission_confirmed: bool = False
    resale_eligibility_confirmed: bool = False
    notes: str = ""

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("模型名称不能为空")
        return cleaned

    @field_validator("aliases", "keywords")
    @classmethod
    def clean_terms(cls, v: list[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for item in v:
            term = item.strip()
            key = term.lower()
            if term and key not in seen:
                seen.add(key)
                result.append(term)
        return result


class ModelCreate(ModelBase):
    pass


class ModelUpdate(ModelBase):
    pass


class ModelReadinessOut(BaseModel):
    ready: bool
    is_integrated: bool
    missing_items: list[str]


class ModelOut(ModelBase):
    id: int
    readiness: ModelReadinessOut
    created_at: str
    updated_at: str


class ModelCreateV1(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: Literal["llm", "video_generation"]
    aliases: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    monitoring_enabled: bool = False
    integration_status: Literal["connected", "not_connected"] = "not_connected"


class ModelPatchV1(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    category: Literal["llm", "video_generation"] | None = None
    aliases: list[str] | None = None
    keywords: list[str] | None = None
    monitoring_enabled: bool | None = None
    integration_status: Literal["connected", "not_connected"] | None = None

    @field_validator("*")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("字段不能为 null")
        return value


class ModelOutV1(ModelCreateV1):
    id: str
    category: Literal["llm", "video_generation", "other"]
    offer_complete: bool
    created_at: str
    updated_at: str


class EvidencePageV1(BaseModel):
    items: list[ObservationV1]
    next_cursor: str | None


class CompetitorInsightsOut(BaseModel):
    top_keywords: list[str]
    selling_points: list[str]
    price_bands: list[dict[str, int | str]]
    cover_suggestions: list[str]


class OpportunityEntryOut(BaseModel):
    rank: int | None = None
    model_id: int
    model_name: str
    category: str
    is_integrated: bool
    readiness_ready: bool
    qualified: bool
    reasons: list[str]
    is_sample_stats: bool = True
    unique_seller_count: int
    valid_sample_count: int
    total_matched_count: int
    total_want_count: int | None = None
    avg_want_count: float | None = None
    price_min: float | None = None
    price_max: float | None = None
    price_median: float | None = None
    missing_seller_count: int
    missing_want_count: int
    missing_price_count: int
    has_demo_data: bool
    top_keywords: list[str]
    sample_preview: list[ProductObservationOut]


class CollectionStatusOut(BaseModel):
    last_success_run: CollectionRunOut | None = None
    latest_run: CollectionRunOut | None = None
    latest_failed: bool
    latest_failure_message: str | None = None
    latest_failure_at: str | None = None
    is_stale: bool
    stale_reason: str | None = None
    next_scheduled_at: str | None = None


class OpportunityBoardOut(BaseModel):
    run: CollectionRunOut | None = None
    status: CollectionStatusOut
    thresholds: dict[str, int]
    ranked: list[OpportunityEntryOut]
    observation_zone: list[OpportunityEntryOut]


class ModelSamplesOut(BaseModel):
    model: ModelOut
    run: CollectionRunOut | None = None
    samples: list[ProductObservationOut]
    insights: CompetitorInsightsOut


class CollectionSettingsOut(BaseModel):
    enabled: bool
    daily_time: str
    timezone: str
    adapter_type: str
    active_fixture: str
    stale_hours: int
    last_scheduled_date: str | None = None
    updated_at: str
    next_scheduled_at: str | None = None


class CollectionSettingsUpdate(BaseModel):
    enabled: bool = False
    daily_time: str = Field(default="09:00", pattern=r"^\d{2}:\d{2}$")
    timezone: str = "Asia/Shanghai"
    adapter_type: str = "offline_fixture"
    active_fixture: str = "offline_day1.json"
    stale_hours: int = Field(default=26, ge=1, le=168)


class TriggerCollectionRequest(BaseModel):
    fixture_name: str | None = None
    simulate_failure: bool = False


class AiSettingsOut(BaseModel):
    base_url: str
    api_key_configured: bool
    api_key_masked: str
    model_name: str
    temperature: float
    updated_at: str


class AiSettingsUpdate(BaseModel):
    base_url: str = ""
    api_key: str | None = None
    model_name: str = "deepseek-chat"
    temperature: float = Field(default=0.6, ge=0.0, le=1.5)


class DraftGenerateRequest(BaseModel):
    angle_hint: str = ""
    version_label: str = ""


class DraftCreateRequest(BaseModel):
    version_label: str = Field(min_length=1, max_length=60)
    title: str = Field(min_length=1, max_length=120)
    price_display: str = Field(default="", max_length=60)
    body: str = Field(min_length=1)
    selling_points: list[str] = Field(default_factory=list)
    cover_layout_notes: str = ""
    status: Literal["draft", "published", "archived"] = "draft"


class DraftUpdateRequest(BaseModel):
    version_label: str = Field(min_length=1, max_length=60)
    title: str = Field(min_length=1, max_length=120)
    price_display: str = Field(default="", max_length=60)
    body: str = Field(min_length=1)
    selling_points: list[str] = Field(default_factory=list)
    cover_layout_notes: str = ""
    status: Literal["draft", "published", "archived"] = "draft"


class DraftOut(BaseModel):
    id: int
    model_id: int
    model_name: str
    version_label: str
    title: str
    price_display: str
    body: str
    selling_points: list[str]
    cover_layout_notes: str
    generator_source: str
    compliance_warnings: list[str]
    status: str
    created_at: str
    updated_at: str


class PublishedListingCreate(BaseModel):
    draft_id: int
    xianyu_url: str = Field(min_length=1)
    published_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    status: Literal["active", "paused", "ended"] = "active"
    notes: str = ""

    @field_validator("xianyu_url")
    @classmethod
    def validate_url(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("闲鱼商品链接不能为空")
        return cleaned


class PublishedListingUpdate(BaseModel):
    xianyu_url: str = Field(min_length=1)
    published_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    status: Literal["active", "paused", "ended"] = "active"
    notes: str = ""


class DailyMetricUpsert(BaseModel):
    views: int | None = Field(default=None, ge=0)
    wants: int | None = Field(default=None, ge=0)
    valid_inquiries: int | None = Field(default=None, ge=0)
    notes: str = ""


class DailyMetricOut(BaseModel):
    id: int
    listing_id: int
    record_date: str
    day_index: int
    views: int | None = None
    wants: int | None = None
    valid_inquiries: int | None = None
    notes: str
    updated_at: str


class PublishedListingOut(BaseModel):
    id: int
    draft_id: int
    model_id: int
    model_name: str
    xianyu_url: str
    draft_title_snapshot: str
    draft_version_snapshot: str
    published_at: str
    status: str
    notes: str
    created_at: str
    updated_at: str


class ListingComparisonRowOut(BaseModel):
    listing: PublishedListingOut
    elapsed_days_7d: int
    recorded_days_7d: int
    window_complete: bool
    views_7d: int | None = None
    wants_7d: int | None = None
    valid_inquiries_7d: int | None = None
    latest_record_date: str | None = None
    daily_metrics: list[DailyMetricOut]


PublicationCount = Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]


class PublicationCreateV1(BaseModel):
    draft_revision_id: ResourceId
    listing_url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4096)]
    published_at: str


class PublicationV1(BaseModel):
    id: str
    draft_id: str
    draft_revision_id: str | None
    model_id: str
    model_name: str
    item_id: str | None
    listing_url: str
    draft_title_snapshot: str
    draft_version_snapshot: str
    published_at: str | None
    published_date: date
    timezone: str | None
    legacy_snapshot_limited: bool
    status: str


class DailyResultUpsertV1(BaseModel):
    views: PublicationCount | None = None
    wants: PublicationCount | None = None
    new_qualified_buyers: PublicationCount | None = None


class DailyResultV1(DailyResultUpsertV1):
    publication_id: str
    date: date


class DailyResultsV1(BaseModel):
    publication_id: str
    published_date: date
    timezone: str | None
    items: list[DailyResultV1]


class TrafficComparisonV1(BaseModel):
    publication_id: str
    window_start_date: date
    window_end_date: date
    qualified_inquiries: int | None
    inquiry_days_observed: int
    days_elapsed: int
    latest_views: PublicationCount | None
    latest_wants: PublicationCount | None


PlaybookRuleType = Literal["keyword", "title_formula", "traffic_angle", "avoid", "winning_pattern"]
PlaybookSource = Literal["manual", "ai_evolved", "trial_feedback"]


class PlaybookRuleCreateV1(BaseModel):
    rule_type: PlaybookRuleType = "traffic_angle"
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=500)]
    global_scope: bool = False
    evidence_summary: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""


class PlaybookRuleOutV1(BaseModel):
    id: str
    model_id: str | None
    rule_type: PlaybookRuleType
    content: str
    source: PlaybookSource
    confidence_score: float
    evidence_summary: str
    created_at: str


class StrategyRecommendRequestV1(BaseModel):
    evidence_run_id: ResourceId | None = None
    use_ai: bool = True


class PlaybookEvolveRequestV1(BaseModel):
    evidence_run_id: ResourceId | None = None
    use_ai: bool = True


class HotKeywordOutV1(BaseModel):
    term: str
    item_hits: int
    want_weight: int
    in_offer: bool = False


class TopCompetitorOutV1(BaseModel):
    item_id: str
    title: str
    price_fen: int | None
    want_count: int | None
    view_count: int | None


class TrafficDirectionOutV1(BaseModel):
    name: str
    angle: str
    target_buyer: str
    recommended_keywords: list[str]
    title_example: str
    rationale: str
    cta_tip: str


class TrialPatternOutV1(BaseModel):
    publication_id: str
    draft_title: str
    version_label: str
    days_elapsed: int
    qualified_inquiries: int | None
    latest_wants: int | None
    latest_views: int | None


class LearningSummaryOutV1(BaseModel):
    total_publications: int
    observed_publications: int
    winning_patterns: list[TrialPatternOutV1]
    underperforming_patterns: list[TrialPatternOutV1]
    status_note: str


class StrategyRecommendationOutV1(BaseModel):
    model_id: str
    model_name: str
    evidence_run_id: str | None
    evidence_source_name: str | None
    sample_count: int
    price_positioning: str
    hot_keywords: list[HotKeywordOutV1]
    top_competitors: list[TopCompetitorOutV1]
    traffic_directions: list[TrafficDirectionOutV1]
    learning_summary: LearningSummaryOutV1
    playbook_rules: list[PlaybookRuleOutV1]
    generator_source: str


class PlaybookEvolveOutV1(BaseModel):
    added_rules: list[PlaybookRuleOutV1]
    rules: list[PlaybookRuleOutV1]
    evidence_run_id: str | None
    generator_source: str

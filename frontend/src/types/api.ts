export type Dataset = 'market' | 'demo';
export type ModelCategoryV1 = 'llm' | 'video_generation';
export type IntegrationStatus = 'connected' | 'not_connected';

export interface ModelV1 {
  id: string;
  name: string;
  category: ModelCategoryV1 | 'other';
  aliases: string[];
  keywords: string[];
  monitoring_enabled: boolean;
  integration_status: IntegrationStatus;
  offer_complete: boolean;
  created_at: string;
  updated_at: string;
}

export interface ModelCreateV1 {
  name: string;
  category: ModelCategoryV1;
  aliases: string[];
  keywords: string[];
  monitoring_enabled: boolean;
  integration_status: IntegrationStatus;
}

export interface ModelPatchV1 {
  name?: string;
  category?: ModelCategoryV1;
  aliases?: string[];
  keywords?: string[];
  monitoring_enabled?: boolean;
  integration_status?: IntegrationStatus;
}

export interface EvidencePageV1 {
  items: ObservationV1[];
  next_cursor: string | null;
}

export interface V1ErrorPayload {
  code: string;
  message: string;
  fields: Record<string, unknown>;
}

export interface V1Job<TResult = Record<string, unknown>> {
  id: string;
  kind: string;
  status: 'queued' | 'running' | 'succeeded' | 'failed';
  result: TResult | null;
  error: V1ErrorPayload | null;
}

export interface CaptureRunV1 {
  id: string;
  dataset: Dataset;
  source_name: string;
  observed_at: string;
  covered_keywords: string[];
  coverage_complete: boolean;
  failed_keywords: string[];
  status: 'running' | 'succeeded' | 'partial' | 'failed' | 'interrupted';
  observation_count: number;
  started_at: string;
  finished_at: string | null;
}

export type OpportunityReasonCodeV1 =
  | 'no_batch'
  | 'no_match'
  | 'insufficient_samples'
  | 'low_demand';

export type OpportunityDataStatusV1 = 'current' | 'stale' | 'empty';

export interface OpportunityEntryV1 {
  model_id: string;
  name: string;
  category: ModelCategoryV1 | 'other';
  integration_status: IntegrationStatus;
  sample_item_count: number;
  valid_sample_count: number;
  seller_count: number;
  want_total: number | null;
  mean_want_count: number | null;
  price_range_fen: [number, number] | null;
  reason_codes: OpportunityReasonCodeV1[];
}

export interface OpportunityBoardV1 {
  run: CaptureRunV1 | null;
  latest_attempt: CaptureRunV1 | null;
  data_status: OpportunityDataStatusV1;
  ranked: OpportunityEntryV1[];
  watching: OpportunityEntryV1[];
}

export interface CaptureSourceV1 {
  id: string;
  name: string;
  dataset: Dataset;
  available: boolean;
  unavailable_reason: string | null;
}

export interface CaptureScheduleV1 {
  enabled: boolean;
  source_id: string;
  timezone: string;
  local_time: string;
  next_run_at: string | null;
  latest_success_at: string | null;
  latest_failure_at: string | null;
}

export interface CaptureScheduleUpdateV1 {
  enabled: boolean;
  source_id: string;
  timezone: string;
  local_time: string;
}

export interface ModelOfferV1 {
  capabilities: string[];
  price_fen: number | null;
  billing_unit: string;
  delivery_method: string;
  usage_limits: string;
  after_sales: string;
  publication_requirements_confirmed: boolean;
}

export interface ModelOfferResponseV1 {
  offer: ModelOfferV1 | null;
  offer_revision_id: string | null;
  offer_complete: boolean;
  created_at?: string;
}

export interface DraftGenerateV1 {
  offer_revision_id: string;
  evidence_run_id?: string | null;
  angle?: string;
}

export interface DraftRevisionV1 {
  draft_id: string;
  revision_id: string;
  offer_revision_id: string | null;
  evidence_run_id: string | null;
  title: string;
  description: string;
  price_display: string;
  selling_points: string[];
  version_label: string;
  cover_layout_notes: string;
  generator_source: string;
  compliance_warnings: string[];
  created_at: string;
}

export interface DraftSummaryV1 extends DraftRevisionV1 {
  latest_revision_id: string;
  initial_revision_id: string;
}

export interface DraftDetailV1 extends DraftSummaryV1 {
  revisions: DraftRevisionV1[];
}

export interface DraftRevisionCreateV1 {
  base_revision_id: string;
  title: string;
  description: string;
  selling_points: string[];
}

export interface PublicationCreateV1 {
  draft_revision_id: string;
  listing_url: string;
  published_at: string;
}

export interface PublicationV1 {
  id: string;
  draft_id: string;
  draft_revision_id: string | null;
  model_id: string;
  model_name: string;
  item_id: string | null;
  listing_url: string;
  draft_title_snapshot: string;
  draft_version_snapshot: string;
  published_at: string | null;
  published_date: string;
  timezone: string | null;
  legacy_snapshot_limited: boolean;
  status: string;
}

export interface DailyResultUpsertV1 {
  views: number | null;
  wants: number | null;
  new_qualified_buyers: number | null;
}

export interface DailyResultV1 extends DailyResultUpsertV1 {
  publication_id: string;
  date: string;
}

export interface DailyResultsV1 {
  publication_id: string;
  published_date: string;
  timezone: string | null;
  items: DailyResultV1[];
}

export interface TrafficComparisonV1 {
  publication_id: string;
  window_start_date: string;
  window_end_date: string;
  qualified_inquiries: number | null;
  inquiry_days_observed: number;
  days_elapsed: number;
  latest_views: number | null;
  latest_wants: number | null;
}

export type PlaybookRuleType =
  | 'keyword'
  | 'title_formula'
  | 'traffic_angle'
  | 'avoid'
  | 'winning_pattern';

export type PlaybookSource = 'manual' | 'ai_evolved' | 'trial_feedback';

export interface PlaybookRuleV1 {
  id: string;
  model_id: string | null;
  rule_type: PlaybookRuleType;
  content: string;
  source: PlaybookSource;
  confidence_score: number;
  evidence_summary: string;
  created_at: string;
}

export interface HotKeywordV1 {
  term: string;
  item_hits: number;
  want_weight: number;
  in_offer: boolean;
}

export interface TopCompetitorV1 {
  item_id: string;
  title: string;
  price_fen: number | null;
  want_count: number | null;
  view_count: number | null;
}

export interface TrafficDirectionV1 {
  name: string;
  angle: string;
  target_buyer: string;
  recommended_keywords: string[];
  title_example: string;
  rationale: string;
  cta_tip: string;
}

export interface TrialPatternV1 {
  publication_id: string;
  draft_title: string;
  version_label: string;
  days_elapsed: number;
  qualified_inquiries: number | null;
  latest_wants: number | null;
  latest_views: number | null;
}

export interface LearningSummaryV1 {
  total_publications: number;
  observed_publications: number;
  winning_patterns: TrialPatternV1[];
  underperforming_patterns: TrialPatternV1[];
  status_note: string;
}

export interface StrategyRecommendationV1 {
  model_id: string;
  model_name: string;
  evidence_run_id: string | null;
  evidence_source_name: string | null;
  sample_count: number;
  price_positioning: string;
  hot_keywords: HotKeywordV1[];
  top_competitors: TopCompetitorV1[];
  traffic_directions: TrafficDirectionV1[];
  learning_summary: LearningSummaryV1;
  playbook_rules: PlaybookRuleV1[];
  generator_source: string;
}

export interface PlaybookEvolveOutV1 {
  added_rules: PlaybookRuleV1[];
  rules: PlaybookRuleV1[];
  evidence_run_id: string | null;
  generator_source: string;
}

export interface ObservationV1 {
  id: string;
  run_id: string;
  item_id: string;
  title: string;
  listing_url: string;
  dataset: Dataset;
  source_name: string;
  seller_id: string | null;
  price_fen: number | null;
  want_count: number | null;
  view_count: number | null;
  description: string | null;
  cover_url: string | null;
  observed_at: string;
}

export interface ProductObservation {
  id: number;
  run_id: number;
  item_id: string;
  title: string;
  url: string;
  seller_id: string | null;
  seller_name: string | null;
  price: number | null;
  want_count: number | null;
  view_count: number | null;
  source: string;
  is_demo: boolean;
  matched_keywords: string[];
  observed_at: string;
}

export interface ProductSummary {
  item_id: string;
  latest_title: string;
  latest_url: string;
  latest_seller_id: string | null;
  latest_seller_name: string | null;
  latest_price: number | null;
  latest_want_count: number | null;
  latest_view_count: number | null;
  latest_source: string;
  is_demo: boolean;
  first_observed_at: string;
  last_observed_at: string;
  observation_count: number;
  matched_keywords: string[];
}

export interface CollectionRun {
  id: number;
  trigger_type: string;
  source: string;
  is_demo: boolean;
  status: string;
  started_at: string;
  finished_at: string;
  total_received: number;
  unique_items_count: number;
  new_observations_count: number;
  error_message: string | null;
}

export interface ImportResult {
  run: CollectionRun | null;
  duplicate_skipped: boolean;
  total_received: number;
  unique_items_count: number;
  new_observations_count: number;
  message: string;
}

export interface ModelReadiness {
  ready: boolean;
  is_integrated: boolean;
  missing_items: string[];
}

export interface MonitoredModel {
  id: number;
  name: string;
  category: 'llm' | 'video' | 'other';
  aliases: string[];
  keywords: string[];
  is_integrated: boolean;
  supported_features: string;
  billing_unit: string;
  price_tiers: string;
  usage_limits: string;
  delivery_method: string;
  after_sales_policy: string;
  category_permission_confirmed: boolean;
  resale_eligibility_confirmed: boolean;
  notes: string;
  readiness: ModelReadiness;
  created_at: string;
  updated_at: string;
}

export interface ModelPayload {
  name: string;
  category: 'llm' | 'video' | 'other';
  aliases: string[];
  keywords: string[];
  is_integrated: boolean;
  supported_features: string;
  billing_unit: string;
  price_tiers: string;
  usage_limits: string;
  delivery_method: string;
  after_sales_policy: string;
  category_permission_confirmed: boolean;
  resale_eligibility_confirmed: boolean;
  notes: string;
}

export interface CompetitorInsights {
  top_keywords: string[];
  selling_points: string[];
  price_bands: Array<{ band: string; count: number }>;
  cover_suggestions: string[];
}

export interface OpportunityEntry {
  rank: number | null;
  model_id: number;
  model_name: string;
  category: string;
  is_integrated: boolean;
  readiness_ready: boolean;
  qualified: boolean;
  reasons: string[];
  is_sample_stats: boolean;
  unique_seller_count: number;
  valid_sample_count: number;
  total_matched_count: number;
  total_want_count: number | null;
  avg_want_count: number | null;
  price_min: number | null;
  price_max: number | null;
  price_median: number | null;
  missing_seller_count: number;
  missing_want_count: number;
  missing_price_count: number;
  has_demo_data: boolean;
  top_keywords: string[];
  sample_preview: ProductObservation[];
}

export interface CollectionStatus {
  last_success_run: CollectionRun | null;
  latest_run: CollectionRun | null;
  latest_failed: boolean;
  latest_failure_message: string | null;
  latest_failure_at: string | null;
  is_stale: boolean;
  stale_reason: string | null;
  next_scheduled_at: string | null;
}

export interface OpportunityBoard {
  run: CollectionRun | null;
  status: CollectionStatus;
  thresholds: { min_valid_samples: number; min_total_wants: number };
  ranked: OpportunityEntry[];
  observation_zone: OpportunityEntry[];
}

export interface ModelSamplesResponse {
  model: MonitoredModel;
  run: CollectionRun | null;
  samples: ProductObservation[];
  insights: CompetitorInsights;
}

export interface CollectionSettings {
  enabled: boolean;
  daily_time: string;
  timezone: string;
  adapter_type: string;
  active_fixture: string;
  stale_hours: number;
  last_scheduled_date: string | null;
  updated_at: string;
  next_scheduled_at: string | null;
}

export interface AiSettings {
  base_url: string;
  api_key_configured: boolean;
  api_key_masked: string;
  model_name: string;
  temperature: number;
  updated_at: string;
}

export interface ListingDraft {
  id: number;
  model_id: number;
  model_name: string;
  version_label: string;
  title: string;
  price_display: string;
  body: string;
  selling_points: string[];
  cover_layout_notes: string;
  generator_source: string;
  compliance_warnings: string[];
  status: 'draft' | 'published' | 'archived';
  created_at: string;
  updated_at: string;
}

export interface PublishedListing {
  id: number;
  draft_id: number;
  model_id: number;
  model_name: string;
  xianyu_url: string;
  draft_title_snapshot: string;
  draft_version_snapshot: string;
  published_at: string;
  status: 'active' | 'paused' | 'ended';
  notes: string;
  created_at: string;
  updated_at: string;
}

export interface DailyMetric {
  id: number;
  listing_id: number;
  record_date: string;
  day_index: number;
  views: number | null;
  wants: number | null;
  valid_inquiries: number | null;
  notes: string;
  updated_at: string;
}

export interface ListingComparisonRow {
  listing: PublishedListing;
  elapsed_days_7d: number;
  recorded_days_7d: number;
  window_complete: boolean;
  views_7d: number | null;
  wants_7d: number | null;
  valid_inquiries_7d: number | null;
  latest_record_date: string | null;
  daily_metrics: DailyMetric[];
}

export type DiscoveryModelCategoryV1 =
  | 'llm'
  | 'video_generation'
  | 'image_generation'
  | 'coding_agent'
  | 'other';

export type DiscoveryModelStatusV1 = 'connected' | 'monitored' | 'unmonitored';
export type DiscoveryRiskLevelV1 = 'low' | 'medium' | 'high';
export type DiscoverySignalTagV1 = '24h飙升' | '新起量黑马' | '高热存量';

export interface DiscoverySummaryV1 {
  total_items: number;
  total_sources: number;
  items_with_growth: number;
  detected_models_count: number;
  unmonitored_opportunity_models: number;
  business_models_count: number;
}

export interface DiscoveryTopItemV1 {
  item_id: string;
  title: string;
  listing_url: string;
  want_count: number | null;
  want_delta_24h: number | null;
  price_fen: number | null;
}

export interface DiscoveryRisingListingV1 {
  item_id: string;
  title: string;
  listing_url: string;
  price_fen: number | null;
  want_count: number | null;
  view_count: number | null;
  want_delta_24h: number | null;
  want_growth_rate: number | null;
  is_new_rising: boolean;
  signal_tag: DiscoverySignalTagV1 | string;
  detected_models: string[];
  business_model: string;
  business_model_label: string;
  scope: string;
  first_seen_at: string;
  observed_at: string;
}

export interface DiscoveryModelHeatV1 {
  model_key: string;
  model_name: string;
  category: DiscoveryModelCategoryV1 | string;
  status: DiscoveryModelStatusV1;
  monitored_model_id: string | null;
  item_count: number;
  seller_count: number;
  want_total: number;
  avg_want_count: number | null;
  want_delta_24h_total: number;
  new_item_count: number;
  price_p25_fen: number | null;
  price_p50_fen: number | null;
  price_p75_fen: number | null;
  heat_score: number;
  opportunity_score: number;
  suggested_keywords: string[];
  top_items: DiscoveryTopItemV1[];
}

export interface DiscoveryBusinessModelV1 {
  key: string;
  label: string;
  description: string;
  risk_level: DiscoveryRiskLevelV1;
  risk_note: string;
  item_count: number;
  seller_count: number;
  want_total: number;
  avg_want_count: number | null;
  want_delta_24h_total: number;
  price_p50_fen: number | null;
  price_range_fen: [number, number] | null;
  share_ratio: number;
  top_items: DiscoveryTopItemV1[];
}

export interface DiscoveryRecommendedModelV1 {
  model_name: string;
  category: DiscoveryModelCategoryV1 | string;
  status: DiscoveryModelStatusV1;
  monitored_model_id: string | null;
  reason: string;
  want_total: number;
  seller_count: number;
  want_delta_24h_total: number;
  price_p50_fen: number | null;
  suggested_aliases: string[];
  suggested_keywords: string[];
}

export interface DiscoveryRecommendedServiceV1 {
  business_model_key: string;
  service_name: string;
  fit_level: 'high' | 'medium' | string;
  risk_level: DiscoveryRiskLevelV1;
  reason: string;
  suggested_entry: string;
  price_p50_fen: number | null;
  want_total: number;
  item_count: number;
  example_titles: string[];
}

export interface DiscoveryEmergingKeywordV1 {
  keyword: string;
  source: 'snowball' | 'catalog' | string;
  item_hits: number;
  want_weight: number;
  category: 'model' | 'business_model' | string;
}

export interface OpportunityDiscoveryV1 {
  window_days: number;
  generated_at: string;
  summary: DiscoverySummaryV1;
  rising_listings: DiscoveryRisingListingV1[];
  model_heat_board: DiscoveryModelHeatV1[];
  business_models: DiscoveryBusinessModelV1[];
  recommended_models_to_launch: DiscoveryRecommendedModelV1[];
  recommended_services_to_expand: DiscoveryRecommendedServiceV1[];
  emerging_keywords: DiscoveryEmergingKeywordV1[];
}

export interface DiscoveryAiBriefV1 {
  generator_source: string;
  headline: string;
  model_launch_advice: string[];
  service_expansion_advice: string[];
  risk_reminders: string[];
  next_explore_keywords: string[];
}

export type RewriteStyle = 'balanced' | 'hook_strong' | 'professional';

export interface RewriteSimilarRequestV1 {
  source_item_id?: string | null;
  source_title: string;
  source_description?: string;
  source_price_fen?: number | null;
  source_want_count?: number | null;
  source_view_count?: number | null;
  business_model_label?: string;
  detected_models?: string[];
  user_need: string;
  style?: RewriteStyle;
  target_model_id?: string | null;
  use_ai?: boolean;
}

export interface RewriteBreakdownV1 {
  hook_analysis: string;
  keyword_layout: string;
  conversion_structure: string;
  risks_removed: string[];
}

export interface RewriteSimilarResponseV1 {
  generator_source: string;
  style: RewriteStyle;
  target_model_id: string | null;
  target_model_name: string | null;
  offer_revision_id: string | null;
  can_save_as_draft: boolean;
  breakdown: RewriteBreakdownV1;
  title: string;
  alt_titles: string[];
  body: string;
  selling_points: string[];
  cover_layout_notes: string;
  adaptation_notes: string;
  compliance_warnings: string[];
}

export interface SaveRewrittenDraftRequestV1 {
  model_id: string;
  title: string;
  description: string;
  selling_points: string[];
  cover_layout_notes: string;
  generator_source: string;
}

export interface SaveRewrittenDraftResponseV1 {
  draft_id: string;
  revision_id: string;
  version_label: string;
  model_id: string;
}

import type {
  AiSettings,
  CaptureRunV1,
  CaptureScheduleUpdateV1,
  CaptureScheduleV1,
  CaptureSourceV1,
  CollectionRun,
  CollectionSettings,
  CollectionStatus,
  DailyMetric,
  DailyResultUpsertV1,
  DailyResultV1,
  DailyResultsV1,
  Dataset,
  DiscoveryAiBriefV1,
  DraftDetailV1,
  DraftGenerateV1,
  DraftRevisionCreateV1,
  DraftRevisionV1,
  DraftSummaryV1,
  EvidencePageV1,
  ImportResult,
  ListingComparisonRow,
  ListingDraft,
  ModelCreateV1,
  ModelOfferResponseV1,
  ModelOfferV1,
  ModelPatchV1,
  ModelPayload,
  ModelSamplesResponse,
  ModelV1,
  MonitoredModel,
  ObservationV1,
  OpportunityBoard,
  OpportunityBoardV1,
  OpportunityDiscoveryV1,
  PlaybookEvolveOutV1,
  PlaybookRuleType,
  PlaybookRuleV1,
  ProductObservation,
  ProductSummary,
  PublicationCreateV1,
  PublicationV1,
  PublishedListing,
  RewriteSimilarRequestV1,
  RewriteSimilarResponseV1,
  SaveRewrittenDraftRequestV1,
  SaveRewrittenDraftResponseV1,
  StrategyRecommendationV1,
  TrafficComparisonV1,
  V1Job,
} from '@/types/api';

export class ApiError extends Error {
  status: number;
  detail: unknown;
  code?: string;
  fields?: Record<string, unknown>;

  constructor(
    message: string,
    status: number,
    detail: unknown,
    code?: string,
    fields?: Record<string, unknown>
  ) {
    super(message);
    this.status = status;
    this.detail = detail;
    this.code = code;
    this.fields = fields;
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let payload: unknown = null;
    try {
      payload = await res.json();
    } catch {
      payload = await res.text();
    }
    let code: string | undefined;
    let fields: Record<string, unknown> | undefined;
    let detail: unknown = payload;
    let message = `请求失败 (${res.status})`;

    if (typeof payload === 'object' && payload !== null && 'error' in payload) {
      const errObj = (payload as { error: unknown }).error;
      detail = errObj;
      if (typeof errObj === 'object' && errObj !== null) {
        const typed = errObj as { code?: unknown; message?: unknown; fields?: unknown };
        if (typeof typed.code === 'string') code = typed.code;
        if (typeof typed.message === 'string' && typed.message) message = typed.message;
        if (typeof typed.fields === 'object' && typed.fields !== null) {
          fields = typed.fields as Record<string, unknown>;
        }
      } else if (typeof errObj === 'string' && errObj) {
        message = errObj;
      }
    } else {
      detail =
        typeof payload === 'object' && payload !== null && 'detail' in payload
          ? (payload as { detail: unknown }).detail
          : payload;
      message =
        typeof detail === 'string'
          ? detail
          : typeof detail === 'object' && detail !== null && 'message' in detail
            ? String((detail as { message: unknown }).message)
            : `请求失败 (${res.status})`;
    }
    throw new ApiError(message, res.status, detail, code, fields);
  }
  return (await res.json()) as T;
}

function requestV1<T>(path: string, init?: RequestInit): Promise<T> {
  return requestJson<T>(`/api/v1${path}`, init);
}

export const api = {
  getOpportunities(params: {
    run_id?: number | null;
    category?: string;
    integrated?: string;
    q?: string;
  } = {}): Promise<OpportunityBoard> {
    const sp = new URLSearchParams();
    if (params.run_id) sp.set('run_id', String(params.run_id));
    if (params.category) sp.set('category', params.category);
    if (params.integrated) sp.set('integrated', params.integrated);
    if (params.q) sp.set('q', params.q);
    const qs = sp.toString();
    return requestJson(`/api/opportunities${qs ? `?${qs}` : ''}`);
  },

  getCollectionStatus(): Promise<CollectionStatus> {
    return requestJson('/api/collections/status');
  },

  getCollectionRuns(limit = 30): Promise<CollectionRun[]> {
    return requestJson(`/api/collections/runs?limit=${limit}`);
  },

  getCollectionSettings(): Promise<CollectionSettings> {
    return requestJson('/api/collections/settings');
  },

  updateCollectionSettings(payload: {
    enabled: boolean;
    daily_time: string;
    timezone: string;
    adapter_type: string;
    active_fixture: string;
    stale_hours: number;
  }): Promise<CollectionSettings> {
    return requestJson('/api/collections/settings', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  triggerCollection(payload: { fixture_name?: string; simulate_failure?: boolean }): Promise<{
    ok: boolean;
    run: CollectionRun | null;
    duplicate_skipped: boolean;
    message: string;
  }> {
    return requestJson('/api/collections/trigger', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  loadDemo(): Promise<{
    ok: boolean;
    models_created: number;
    run: CollectionRun | null;
    duplicate_skipped: boolean;
    message: string;
  }> {
    return requestJson('/api/collections/load-demo', { method: 'POST' });
  },

  importCsv(file: File, source = 'csv_import', isDemo = false): Promise<ImportResult> {
    const form = new FormData();
    form.append('file', file);
    form.append('source', source);
    form.append('is_demo', String(isDemo));
    return requestJson('/api/samples/import-csv', { method: 'POST', body: form });
  },

  importJsonFile(file: File, source = 'json_import', isDemo = false): Promise<ImportResult> {
    const form = new FormData();
    form.append('file', file);
    form.append('source', source);
    form.append('is_demo', String(isDemo));
    return requestJson('/api/samples/import-json', { method: 'POST', body: form });
  },

  submitImportV1(payload: {
    file: File;
    dataset: Dataset;
    source_name: string;
    observed_at: string;
    covered_keywords?: string[];
    coverage_complete?: boolean;
    idempotencyKey?: string;
  }): Promise<{ job_id: string }> {
    const form = new FormData();
    form.append('file', payload.file);
    form.append('dataset', payload.dataset);
    form.append('source_name', payload.source_name);
    form.append('observed_at', payload.observed_at);
    for (const kw of payload.covered_keywords ?? []) {
      form.append('covered_keywords', kw);
    }
    form.append('coverage_complete', String(Boolean(payload.coverage_complete)));
    const headers: Record<string, string> = {};
    if (payload.idempotencyKey) {
      headers['Idempotency-Key'] = payload.idempotencyKey;
    }
    return requestV1('/imports', { method: 'POST', body: form, headers });
  },

  getJobV1<TResult = { run_id?: string }>(jobId: string): Promise<V1Job<TResult>> {
    return requestV1(`/jobs/${encodeURIComponent(jobId)}`);
  },

  getOpportunitiesV1(dataset: Dataset = 'market'): Promise<OpportunityBoardV1> {
    return requestV1(`/opportunities?dataset=${encodeURIComponent(dataset)}`);
  },

  getOpportunityDiscoveryV1(days = 7): Promise<OpportunityDiscoveryV1> {
    return requestV1(`/opportunity-discovery?days=${encodeURIComponent(String(days))}`);
  },

  generateDiscoveryAiBriefV1(
    payload: { days?: number; use_ai?: boolean } = {}
  ): Promise<DiscoveryAiBriefV1> {
    return requestV1('/opportunity-discovery/ai-brief', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        days: payload.days ?? 7,
        use_ai: payload.use_ai ?? true,
      }),
    });
  },

  rewriteSimilarViralV1(payload: RewriteSimilarRequestV1): Promise<RewriteSimilarResponseV1> {
    return requestV1('/opportunity-discovery/rewrite-similar', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  saveRewrittenDraftV1(payload: SaveRewrittenDraftRequestV1): Promise<SaveRewrittenDraftResponseV1> {
    return requestV1('/opportunity-discovery/save-draft', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  getCaptureSourcesV1(): Promise<{ items: CaptureSourceV1[] }> {
    return requestV1('/capture-sources');
  },

  getCaptureScheduleV1(): Promise<CaptureScheduleV1> {
    return requestV1('/capture-schedule');
  },

  updateCaptureScheduleV1(payload: CaptureScheduleUpdateV1): Promise<CaptureScheduleV1> {
    return requestV1('/capture-schedule', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  triggerCaptureRunV1(payload: {
    source_id: string;
    idempotencyKey?: string;
  }): Promise<{ job_id: string }> {
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (payload.idempotencyKey && payload.idempotencyKey.trim()) {
      headers['Idempotency-Key'] = payload.idempotencyKey.trim();
    }
    return requestV1('/capture-runs', {
      method: 'POST',
      headers,
      body: JSON.stringify({ source_id: payload.source_id }),
    });
  },

  getCaptureRunsV1(dataset: Dataset = 'market'): Promise<{ items: CaptureRunV1[] }> {
    return requestV1(`/capture-runs?dataset=${encodeURIComponent(dataset)}`);
  },

  getObservationsV1(params: {
    run_id?: string;
    item_id?: string;
    dataset?: Dataset;
  }): Promise<{ items: ObservationV1[] }> {
    const sp = new URLSearchParams();
    if (params.run_id) sp.set('run_id', params.run_id);
    if (params.item_id) sp.set('item_id', params.item_id);
    if (params.dataset) sp.set('dataset', params.dataset);
    return requestV1(`/observations?${sp.toString()}`);
  },

  getModelsV1(): Promise<{ items: ModelV1[] }> {
    return requestV1('/models');
  },

  createModelV1(payload: ModelCreateV1): Promise<ModelV1> {
    return requestV1('/models', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  patchModelV1(modelId: string, payload: ModelPatchV1): Promise<ModelV1> {
    return requestV1(`/models/${encodeURIComponent(modelId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  getModelEvidenceV1(
    modelId: string,
    params: { run_id?: string; dataset?: Dataset; limit?: number; cursor?: string } = {}
  ): Promise<EvidencePageV1> {
    const sp = new URLSearchParams();
    if (params.run_id) sp.set('run_id', params.run_id);
    if (params.dataset) sp.set('dataset', params.dataset);
    if (params.limit !== undefined) sp.set('limit', String(params.limit));
    if (params.cursor) sp.set('cursor', params.cursor);
    const qs = sp.toString();
    return requestV1(
      `/opportunities/${encodeURIComponent(modelId)}/evidence${qs ? `?${qs}` : ''}`
    );
  },

  getModelOfferV1(modelId: string): Promise<ModelOfferResponseV1> {
    return requestV1(`/models/${encodeURIComponent(modelId)}/offer`);
  },

  saveModelOfferV1(modelId: string, payload: ModelOfferV1): Promise<ModelOfferResponseV1> {
    return requestV1(`/models/${encodeURIComponent(modelId)}/offer`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  getModelDraftsV1(modelId: string): Promise<{ items: DraftSummaryV1[] }> {
    return requestV1(`/models/${encodeURIComponent(modelId)}/drafts`);
  },

  generateDraftV1(
    modelId: string,
    payload: DraftGenerateV1,
    idempotencyKey?: string
  ): Promise<{ job_id: string }> {
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (idempotencyKey && idempotencyKey.trim()) {
      headers['Idempotency-Key'] = idempotencyKey.trim();
    }
    return requestV1(`/models/${encodeURIComponent(modelId)}/drafts`, {
      method: 'POST',
      headers,
      body: JSON.stringify(payload),
    });
  },

  getDraftDetailV1(draftId: string): Promise<DraftDetailV1> {
    return requestV1(`/drafts/${encodeURIComponent(draftId)}`);
  },

  getDraftRevisionV1(draftId: string, revisionId: string): Promise<DraftRevisionV1> {
    return requestV1(
      `/drafts/${encodeURIComponent(draftId)}?revision_id=${encodeURIComponent(revisionId)}`
    );
  },

  saveDraftRevisionV1(
    draftId: string,
    payload: DraftRevisionCreateV1,
    idempotencyKey?: string
  ): Promise<DraftRevisionV1> {
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (idempotencyKey && idempotencyKey.trim()) {
      headers['Idempotency-Key'] = idempotencyKey.trim();
    }
    return requestV1(`/drafts/${encodeURIComponent(draftId)}/revisions`, {
      method: 'POST',
      headers,
      body: JSON.stringify(payload),
    });
  },

  recommendDraftStrategyV1(
    modelId: string,
    payload: { evidence_run_id?: string | null; use_ai?: boolean } = {}
  ): Promise<StrategyRecommendationV1> {
    return requestV1(`/models/${encodeURIComponent(modelId)}/strategy-recommendations`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        evidence_run_id: payload.evidence_run_id ?? null,
        use_ai: payload.use_ai ?? true,
      }),
    });
  },

  getModelPlaybookV1(modelId: string): Promise<{ items: PlaybookRuleV1[] }> {
    return requestV1(`/models/${encodeURIComponent(modelId)}/playbook`);
  },

  addPlaybookRuleV1(
    modelId: string,
    payload: {
      rule_type: PlaybookRuleType;
      content: string;
      global_scope?: boolean;
      evidence_summary?: string;
    }
  ): Promise<PlaybookRuleV1> {
    return requestV1(`/models/${encodeURIComponent(modelId)}/playbook`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  deletePlaybookRuleV1(modelId: string, ruleId: string): Promise<{ deleted: boolean }> {
    return requestV1(
      `/models/${encodeURIComponent(modelId)}/playbook/${encodeURIComponent(ruleId)}`,
      { method: 'DELETE' }
    );
  },

  evolveModelPlaybookV1(
    modelId: string,
    payload: { evidence_run_id?: string | null; use_ai?: boolean } = {}
  ): Promise<PlaybookEvolveOutV1> {
    return requestV1(`/models/${encodeURIComponent(modelId)}/playbook/evolve`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        evidence_run_id: payload.evidence_run_id ?? null,
        use_ai: payload.use_ai ?? true,
      }),
    });
  },

  getPublicationsV1(): Promise<{ items: PublicationV1[] }> {
    return requestV1('/publications');
  },

  createPublicationV1(
    payload: PublicationCreateV1,
    idempotencyKey?: string
  ): Promise<PublicationV1> {
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (idempotencyKey && idempotencyKey.trim()) {
      headers['Idempotency-Key'] = idempotencyKey.trim();
    }
    return requestV1('/publications', {
      method: 'POST',
      headers,
      body: JSON.stringify(payload),
    });
  },

  getPublicationDailyResultsV1(publicationId: string): Promise<DailyResultsV1> {
    return requestV1(`/publications/${encodeURIComponent(publicationId)}/daily-results`);
  },

  upsertPublicationDailyResultV1(
    publicationId: string,
    dateStr: string,
    payload: DailyResultUpsertV1
  ): Promise<DailyResultV1> {
    return requestV1(
      `/publications/${encodeURIComponent(publicationId)}/daily-results/${encodeURIComponent(dateStr)}`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      }
    );
  },

  getTrafficComparisonV1(
    publicationIds: string[]
  ): Promise<{ items: TrafficComparisonV1[] }> {
    const sp = new URLSearchParams();
    for (const id of publicationIds) {
      sp.append('publication_id', id);
    }
    return requestV1(`/traffic-comparison?${sp.toString()}`);
  },

  getProducts(params: {
    q?: string;
    source?: string;
    missing_only?: boolean;
    run_id?: number | null;
  } = {}): Promise<ProductSummary[]> {
    const sp = new URLSearchParams();
    if (params.q) sp.set('q', params.q);
    if (params.source) sp.set('source', params.source);
    if (params.missing_only) sp.set('missing_only', 'true');
    if (params.run_id) sp.set('run_id', String(params.run_id));
    const qs = sp.toString();
    return requestJson(`/api/products${qs ? `?${qs}` : ''}`);
  },

  getProductHistory(itemId: string): Promise<ProductObservation[]> {
    return requestJson(`/api/products/${encodeURIComponent(itemId)}/history`);
  },

  getModels(): Promise<MonitoredModel[]> {
    return requestJson('/api/models');
  },

  createModel(payload: ModelPayload): Promise<MonitoredModel> {
    return requestJson('/api/models', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  updateModel(id: number, payload: ModelPayload): Promise<MonitoredModel> {
    return requestJson(`/api/models/${id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  deleteModel(id: number): Promise<{ deleted: boolean }> {
    return requestJson(`/api/models/${id}`, { method: 'DELETE' });
  },

  getModelSamples(modelId: number, runId?: number | null): Promise<ModelSamplesResponse> {
    const qs = runId ? `?run_id=${runId}` : '';
    return requestJson(`/api/models/${modelId}/samples${qs}`);
  },

  getAiSettings(): Promise<AiSettings> {
    return requestJson('/api/settings/ai');
  },

  updateAiSettings(payload: {
    base_url: string;
    api_key?: string;
    model_name: string;
    temperature: number;
  }): Promise<AiSettings> {
    return requestJson('/api/settings/ai', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  getDrafts(modelId?: number): Promise<ListingDraft[]> {
    const qs = modelId ? `?model_id=${modelId}` : '';
    return requestJson(`/api/drafts${qs}`);
  },

  generateDraft(
    modelId: number,
    payload: { angle_hint?: string; version_label?: string }
  ): Promise<ListingDraft> {
    return requestJson(`/api/models/${modelId}/drafts/generate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  createManualDraft(
    modelId: number,
    payload: {
      version_label: string;
      title: string;
      price_display: string;
      body: string;
      selling_points: string[];
      cover_layout_notes: string;
      status: 'draft' | 'published' | 'archived';
    }
  ): Promise<ListingDraft> {
    return requestJson(`/api/models/${modelId}/drafts`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  updateDraft(
    draftId: number,
    payload: {
      version_label: string;
      title: string;
      price_display: string;
      body: string;
      selling_points: string[];
      cover_layout_notes: string;
      status: 'draft' | 'published' | 'archived';
    }
  ): Promise<ListingDraft> {
    return requestJson(`/api/drafts/${draftId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  deleteDraft(draftId: number): Promise<{ deleted: boolean }> {
    return requestJson(`/api/drafts/${draftId}`, { method: 'DELETE' });
  },

  getListings(modelId?: number): Promise<PublishedListing[]> {
    const qs = modelId ? `?model_id=${modelId}` : '';
    return requestJson(`/api/listings${qs}`);
  },

  createListing(payload: {
    draft_id: number;
    xianyu_url: string;
    published_at: string;
    status: 'active' | 'paused' | 'ended';
    notes: string;
  }): Promise<PublishedListing> {
    return requestJson('/api/listings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },

  deleteListing(listingId: number): Promise<{ deleted: boolean }> {
    return requestJson(`/api/listings/${listingId}`, { method: 'DELETE' });
  },

  getListingsCompare(modelId?: number): Promise<ListingComparisonRow[]> {
    const qs = modelId ? `?model_id=${modelId}` : '';
    return requestJson(`/api/listings/compare${qs}`);
  },

  upsertDailyMetric(
    listingId: number,
    recordDate: string,
    payload: {
      views: number | null;
      wants: number | null;
      valid_inquiries: number | null;
      notes: string;
    }
  ): Promise<DailyMetric> {
    return requestJson(`/api/listings/${listingId}/metrics/${recordDate}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
  },
};

export async function pollJobV1<TResult = { run_id?: string }>(
  jobId: string,
  options: {
    timeoutMs?: number;
    intervalMs?: number;
    onUpdate?: (job: V1Job<TResult>) => void;
  } = {}
): Promise<V1Job<TResult>> {
  const timeoutMs = options.timeoutMs ?? 15000;
  const intervalMs = options.intervalMs ?? 100;
  const deadline = Date.now() + timeoutMs;

  while (Date.now() < deadline) {
    const job = await api.getJobV1<TResult>(jobId);
    options.onUpdate?.(job);
    if (job.status === 'succeeded' || job.status === 'failed') {
      return job;
    }
    await new Promise((resolve) => window.setTimeout(resolve, intervalMs));
  }
  throw new Error('任务执行超时，请刷新后查看运行记录');
}

import type {
  AiSettings,
  CollectionRun,
  CollectionSettings,
  CollectionStatus,
  DailyMetric,
  ImportResult,
  ListingComparisonRow,
  ListingDraft,
  ModelPayload,
  ModelSamplesResponse,
  MonitoredModel,
  OpportunityBoard,
  ProductObservation,
  ProductSummary,
  PublishedListing,
} from '@/types/api';

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(message: string, status: number, detail: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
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
    const detail =
      typeof payload === 'object' && payload !== null && 'detail' in payload
        ? (payload as { detail: unknown }).detail
        : payload;
    const message =
      typeof detail === 'string'
        ? detail
        : typeof detail === 'object' && detail !== null && 'message' in detail
          ? String((detail as { message: unknown }).message)
          : `请求失败 (${res.status})`;
    throw new ApiError(message, res.status, detail);
  }
  return (await res.json()) as T;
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

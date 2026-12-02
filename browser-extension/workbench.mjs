import { parseMarketPage } from './market.mjs';

export const DEFAULT_API_BASE = 'http://127.0.0.1:8000';

const DEFAULT_TIMEZONE = 'Asia/Shanghai';
const MS_PER_DAY = 86_400_000;
const LOCAL_HOSTS = new Set(['127.0.0.1', 'localhost']);
const DETAIL_HOSTS = new Set(['goofish.com', 'www.goofish.com', 'm.goofish.com', '2.taobao.com']);
const LIST_HOSTS = new Set(['goofish.com', 'www.goofish.com', 'm.goofish.com']);
const DETAIL_PATHS = new Set(['/item', '/item.htm']);
const LIST_PATH_PREFIXES = ['/personal', '/my-publish', '/seller', '/publish'];

export function normalizeApiBase(raw) {
  if (typeof raw !== 'string' || !raw.trim()) {
    throw new Error('请输入本机 FishCompass 地址，例如 http://127.0.0.1:8000。');
  }

  let parsed;
  try {
    parsed = new URL(raw.trim());
  } catch {
    throw new Error('本机服务地址格式无效，请输入如 http://127.0.0.1:8000 的地址。');
  }

  if (parsed.protocol !== 'http:') {
    throw new Error('仅支持本机 HTTP 服务地址（http://127.0.0.1 或 http://localhost）。');
  }

  if (!LOCAL_HOSTS.has(parsed.hostname.toLowerCase())) {
    throw new Error('仅允许连接本机地址（127.0.0.1 或 localhost），禁止连接外部服务器。');
  }

  const trimmedPath = parsed.pathname.replace(/\/+$/, '');
  if (parsed.username || parsed.password || parsed.search || parsed.hash || trimmedPath !== '') {
    throw new Error('本机服务地址仅应包含协议、主机和端口，例如 http://127.0.0.1:8000。');
  }

  return parsed.origin;
}

export function isSupportedXianyuTabUrl(rawUrl) {
  if (typeof rawUrl !== 'string' || !rawUrl.trim()) {
    return {
      ok: false,
      error: '无法读取当前标签页地址，请先打开闲鱼商品详情页，或个人主页“我的发布”。',
    };
  }

  let parsed;
  try {
    parsed = new URL(rawUrl);
  } catch {
    return {
      ok: false,
      error: '当前页面地址无效，请先打开闲鱼商品详情页，或个人主页“我的发布”。',
    };
  }

  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    return {
      ok: false,
      error: '当前是浏览器内置或本地页面，无法读取。请先切换到闲鱼商品详情页，或个人主页“我的发布”。',
    };
  }

  const host = parsed.hostname.toLowerCase();
  const path = (parsed.pathname.replace(/\/+$/, '') || '/').toLowerCase();

  if (!DETAIL_HOSTS.has(host)) {
    return {
      ok: false,
      error: '当前不是闲鱼页面，请先打开闲鱼（goofish.com）商品详情页，或个人主页“我的发布”。',
    };
  }

  if (DETAIL_PATHS.has(path)) {
    return { ok: true, pageTypeHint: 'detail' };
  }

  const marketPage = parseMarketPage(rawUrl);
  if (marketPage) {
    return { ok: true, pageTypeHint: marketPage.kind === 'search' ? 'search_results' : 'seller_listings' };
  }

  if (LIST_HOSTS.has(host) && LIST_PATH_PREFIXES.some((prefix) => path === prefix || path.startsWith(`${prefix}/`))) {
    return { ok: true, pageTypeHint: 'my_listings' };
  }

  if (path === '/search' || path.startsWith('/search/')) {
    return {
      ok: false,
      error: '请先输入关键词并打开闲鱼搜索结果页。',
    };
  }

  return {
    ok: false,
    error: '当前闲鱼页面暂不支持读取，请打开具体商品详情页，或个人主页“我的发布”。',
  };
}

export function dateInTimezone(timeZone, now = new Date()) {
  const instant = now instanceof Date ? now : new Date(now);
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: timeZone || DEFAULT_TIMEZONE,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(instant);
  const values = Object.fromEntries(parts.map(({ type, value }) => [type, value]));
  return `${values.year}-${values.month}-${values.day}`;
}

function parseCalendarDateUtc(isoDate) {
  if (typeof isoDate !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(isoDate)) {
    return null;
  }
  const [year, month, day] = isoDate.split('-').map(Number);
  return Date.UTC(year, month - 1, day);
}

export function computeTrialContext(publication, dailyResults, todayDate) {
  const items = Array.isArray(dailyResults) ? dailyResults : (dailyResults?.items ?? []);
  const publishedDate = publication?.published_date ?? dailyResults?.published_date ?? null;
  const targetDate = todayDate ?? dateInTimezone(publication?.timezone ?? dailyResults?.timezone);

  const publishedMs = parseCalendarDateUtc(publishedDate);
  const todayMs = parseCalendarDateUtc(targetDate);

  let dayIndex = null;
  let inWindow = false;
  let isBeforePublish = false;
  let windowLabel = '未知测款周期';

  if (publishedMs !== null && todayMs !== null) {
    dayIndex = Math.round((todayMs - publishedMs) / MS_PER_DAY) + 1;
    isBeforePublish = dayIndex < 1;
    inWindow = dayIndex >= 1 && dayIndex <= 7;
    if (isBeforePublish) {
      windowLabel = '上架日期晚于今日';
    } else if (inWindow) {
      windowLabel = `7天测款 第 ${dayIndex}/7 天`;
    } else {
      windowLabel = `已超出7天测款期（第 ${dayIndex} 天）`;
    }
  }

  const todayRecord = items.find((item) => item?.date === targetDate) ?? null;
  const previousCandidates = items.filter(
    (item) =>
      typeof item?.date === 'string' &&
      item.date < targetDate &&
      ((item.views !== null && item.views !== undefined) ||
        (item.wants !== null && item.wants !== undefined))
  );
  previousCandidates.sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));
  const latestPreviousRecord = previousCandidates[0] ?? null;

  return {
    dayIndex,
    inWindow,
    isBeforePublish,
    windowLabel,
    todayRecord,
    latestPreviousRecord,
  };
}

export function detectMetricRegressions(incoming, baseline) {
  if (!incoming || !baseline) return [];

  const warnings = [];
  const labelPrefix = baseline.date ? `${baseline.date} 记录` : '已有记录';

  if (
    typeof incoming.views === 'number' &&
    Number.isFinite(incoming.views) &&
    typeof baseline.views === 'number' &&
    Number.isFinite(baseline.views) &&
    incoming.views < baseline.views
  ) {
    warnings.push(`浏览量低于 ${labelPrefix}（当前 ${incoming.views} < ${baseline.views}），请核对后再同步。`);
  }

  if (
    typeof incoming.wants === 'number' &&
    Number.isFinite(incoming.wants) &&
    typeof baseline.wants === 'number' &&
    Number.isFinite(baseline.wants) &&
    incoming.wants < baseline.wants
  ) {
    warnings.push(`想要数低于 ${labelPrefix}（当前 ${incoming.wants} < ${baseline.wants}），请核对后再同步。`);
  }

  return warnings;
}

export function parseOptionalMetricInput(raw) {
  if (raw === null || raw === undefined) return null;

  if (typeof raw === 'number') {
    if (!Number.isFinite(raw) || !Number.isInteger(raw)) {
      throw new Error('请输入有效的非负整数。');
    }
    if (raw < 0) {
      throw new Error('数值不能为负数，请输入非负整数。');
    }
    if (!Number.isSafeInteger(raw)) {
      throw new Error('数值超出有效非负整数范围。');
    }
    return raw === 0 ? 0 : raw;
  }

  if (typeof raw === 'string') {
    const trimmed = raw.trim();
    if (trimmed === '') return null;
    if (/^-\d+(?:\.\d+)?$/.test(trimmed)) {
      throw new Error('数值不能为负数，请输入非负整数。');
    }
    if (!/^\d+$/.test(trimmed)) {
      throw new Error('请输入有效的非负整数。');
    }
    const parsed = Number(trimmed);
    if (!Number.isSafeInteger(parsed)) {
      throw new Error('数值超出有效非负整数范围。');
    }
    return parsed;
  }

  throw new Error('请输入有效的非负整数。');
}

export function buildDailyResultPayload(
  { views, wants, new_qualified_buyers } = {},
  existingToday = null
) {
  const normalizedViews = views === undefined ? null : parseOptionalMetricInput(views);
  const normalizedWants = wants === undefined ? null : parseOptionalMetricInput(wants);
  const normalizedInquiries =
    new_qualified_buyers === undefined
      ? (existingToday?.new_qualified_buyers ?? null)
      : parseOptionalMetricInput(new_qualified_buyers);

  return {
    views: normalizedViews,
    wants: normalizedWants,
    new_qualified_buyers: normalizedInquiries,
  };
}

export function matchListItemsToPublications(extractedItems, publications) {
  const byItemId = new Map();
  for (const publication of publications ?? []) {
    const key = publication?.item_id === null || publication?.item_id === undefined
      ? ''
      : String(publication.item_id).trim();
    if (key && !byItemId.has(key)) {
      byItemId.set(key, publication);
    }
  }

  const matched = [];
  const unmatched = [];
  for (const extracted of extractedItems ?? []) {
    const key = extracted?.item_id === null || extracted?.item_id === undefined
      ? ''
      : String(extracted.item_id).trim();
    const publication = key ? byItemId.get(key) : undefined;
    if (publication) {
      matched.push({ extracted, publication });
    } else {
      unmatched.push(extracted);
    }
  }

  return { matched, unmatched };
}

function formatBackendError(body, status) {
  const structured = body?.error;
  if (structured && typeof structured === 'object') {
    const baseMessage = typeof structured.message === 'string' && structured.message
      ? structured.message
      : `本机工作台请求失败 (${status})`;
    const fields = structured.fields && typeof structured.fields === 'object' ? structured.fields : null;
    const fieldDetails = fields
      ? Object.values(fields)
          .filter((value) => typeof value === 'string' && value.trim())
          .join('；')
      : '';
    const message = fieldDetails && !baseMessage.includes(fieldDetails)
      ? `${baseMessage}：${fieldDetails}`
      : baseMessage;
    return {
      message,
      code: typeof structured.code === 'string' ? structured.code : null,
      fields,
    };
  }

  if (body?.detail !== undefined) {
    const detailMessage = typeof body.detail === 'string'
      ? body.detail
      : (typeof body.detail?.message === 'string' ? body.detail.message : JSON.stringify(body.detail));
    return { message: detailMessage, code: null, fields: null };
  }

  return { message: `本机工作台请求失败 (${status})`, code: null, fields: null };
}

export function createWorkbenchClient(apiBase = DEFAULT_API_BASE, fetchImpl = globalThis.fetch) {
  const base = normalizeApiBase(apiBase);
  if (typeof fetchImpl !== 'function') {
    throw new Error('缺少可用的 fetch 实现，无法请求本机工作台。');
  }

  async function requestJson(path, init = {}) {
    const url = `${base}${path.startsWith('/') ? path : `/${path}`}`;
    const headers = {
      ...(init?.headers ?? {}),
      ...(init?.body !== undefined ? { 'Content-Type': 'application/json' } : {}),
    };

    let response;
    try {
      response = await fetchImpl(url, {
        ...init,
        credentials: 'omit',
        redirect: 'error',
        headers,
      });
    } catch (cause) {
      const error = new Error(
        `无法连接本机 FishCompass（${base}），请确认已运行 start-windows.ps1 启动服务。`
      );
      error.isNetworkError = true;
      error.cause = cause;
      throw error;
    }

    const body = await response.json().catch(() => null);
    if (!response.ok) {
      const parsed = formatBackendError(body, response.status);
      const error = new Error(parsed.message);
      error.status = response.status;
      error.code = parsed.code;
      error.fields = parsed.fields;
      throw error;
    }
    return body;
  }

  return {
    apiBase: base,
    requestJson,
    listPublications() {
      return requestJson('/api/v1/publications');
    },
    saveMarketSample(payload) {
      return requestJson('/api/v1/browser-market/samples', {
        method: 'POST',
        body: JSON.stringify(payload),
        signal: AbortSignal.timeout(12_000),
      });
    },
    marketOpportunities({ source = '', sort = 'trending', limit = 30, offset = 0 } = {}) {
      const query = new URLSearchParams({ sort, limit });
      if (source) query.set('source', source);
      if (offset) query.set('offset', offset);
      return requestJson(`/api/v1/browser-market/opportunities?${query}`, { signal: AbortSignal.timeout(12_000) });
    },
    keywordSuggestions(need, seed) {
      return requestJson('/api/v1/browser-market/keyword-suggestions', {
        method: 'POST',
        body: JSON.stringify({ need, seed }),
        signal: AbortSignal.timeout(12_000),
      });
    },
    getModelOffer(modelId) {
      return requestJson(`/api/v1/models/${encodeURIComponent(modelId)}/offer`);
    },
    generateDraft(modelId, payload) {
      return requestJson(`/api/v1/models/${encodeURIComponent(modelId)}/drafts`, {
        method: 'POST',
        body: JSON.stringify(payload),
      });
    },
    getJob(jobId) {
      return requestJson(`/api/v1/jobs/${encodeURIComponent(jobId)}`);
    },
    getDailyResults(publicationId) {
      return requestJson(`/api/v1/publications/${encodeURIComponent(String(publicationId))}/daily-results`);
    },
    upsertDailyResult(publicationId, date, payload) {
      return requestJson(
        `/api/v1/publications/${encodeURIComponent(String(publicationId))}/daily-results/${encodeURIComponent(String(date))}`,
        {
          method: 'PUT',
          body: JSON.stringify(payload),
        }
      );
    },
    listModels() {
      return requestJson('/api/v1/models');
    },
    createModel({
      name,
      category,
      aliases = [],
      keywords = [],
      monitoring_enabled = false,
      integration_status = 'not_connected',
    }) {
      return requestJson('/api/v1/models', {
        method: 'POST',
        body: JSON.stringify({
          name,
          category,
          aliases,
          keywords,
          monitoring_enabled,
          integration_status,
        }),
      });
    },
    opportunityDiscovery(days = 7) {
      const query = new URLSearchParams({ days: String(days) });
      return requestJson(`/api/v1/opportunity-discovery?${query}`, {
        signal: AbortSignal.timeout(12_000),
      });
    },
    explorePlan({ mode = 'all', max_keywords = 8, exclude_recent_hours = 6 } = {}) {
      return requestJson('/api/v1/opportunity-discovery/explore-plan', {
        method: 'POST',
        body: JSON.stringify({ mode, max_keywords, exclude_recent_hours }),
        signal: AbortSignal.timeout(12_000),
      });
    },
    discoveryAiBrief({ days = 7, use_ai = true } = {}) {
      return requestJson('/api/v1/opportunity-discovery/ai-brief', {
        method: 'POST',
        body: JSON.stringify({ days, use_ai }),
        signal: AbortSignal.timeout(30_000),
      });
    },
    listModelDrafts(modelId) {
      return requestJson(`/api/v1/models/${encodeURIComponent(String(modelId))}/drafts`);
    },
    registerPublication({ draft_revision_id, listing_url, published_at }) {
      return requestJson('/api/v1/publications', {
        method: 'POST',
        body: JSON.stringify({ draft_revision_id, listing_url, published_at }),
      });
    },
  };
}

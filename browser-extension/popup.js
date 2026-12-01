import { extractVisiblePage } from './extract.mjs';
import { saveCurrentMarketPage } from './market-popup.mjs';
import {
  DEFAULT_API_BASE,
  normalizeApiBase,
  isSupportedXianyuTabUrl,
  dateInTimezone,
  computeTrialContext,
  detectMetricRegressions,
  parseOptionalMetricInput,
  buildDailyResultPayload,
  matchListItemsToPublications,
  createWorkbenchClient,
} from './workbench.mjs';

const STORAGE_KEY_API_BASE = 'apiBase';

// Core controls
const readButton = document.querySelector('#read-page');
const statusBanner = document.querySelector('#status');

// Stage 1: Detail mode elements
const detailSection = document.querySelector('#detail-section');
const detailTitle = document.querySelector('#detail-title');
const detailTrialBadge = document.querySelector('#detail-trial-badge');
const detailItemId = document.querySelector('#detail-item-id');
const detailPrice = document.querySelector('#detail-price');
const detailPublication = document.querySelector('#detail-publication');
const detailEvidence = document.querySelector('#detail-evidence');
const detailFallbackWarn = document.querySelector('#detail-fallback-warn');
const detailMatchedPanel = document.querySelector('#detail-matched-panel');
const detailBaseline = document.querySelector('#detail-baseline');
const inputViews = document.querySelector('#input-views');
const inputWants = document.querySelector('#input-wants');
const inputInquiries = document.querySelector('#input-inquiries');
const detailRegression = document.querySelector('#detail-regression');
const syncDetailButton = document.querySelector('#sync-detail');

// Stage 1: Unregistered & quick register elements
const detailUnregisteredPanel = document.querySelector('#detail-unregistered-panel');
const openWorkbenchDetailButton = document.querySelector('#open-workbench-detail');
const quickRegisterDetails = document.querySelector('#quick-register-details');
const registerModelSelect = document.querySelector('#register-model');
const registerDraftSelect = document.querySelector('#register-draft');
const quickRegisterSubmitButton = document.querySelector('#quick-register-submit');
const quickRegisterStatus = document.querySelector('#quick-register-status');

// Stage 2: Batch mode elements
const batchSection = document.querySelector('#batch-section');
const batchSummary = document.querySelector('#batch-summary');
const batchToolbar = document.querySelector('#batch-toolbar');
const batchSelectAllButton = document.querySelector('#batch-select-all');
const batchClearAllButton = document.querySelector('#batch-clear-all');
const batchSelectedHint = document.querySelector('#batch-selected-hint');
const batchList = document.querySelector('#batch-list');
const batchEmptyMatched = document.querySelector('#batch-empty-matched');
const syncBatchButton = document.querySelector('#sync-batch');
const batchUnmatchedDetails = document.querySelector('#batch-unmatched-details');
const batchUnmatchedSummary = document.querySelector('#batch-unmatched-summary');
const batchUnmatchedList = document.querySelector('#batch-unmatched-list');
const openWorkbenchBatchButton = document.querySelector('#open-workbench-batch');

// Settings elements
const apiBaseInput = document.querySelector('#api-base-input');
const saveApiBaseButton = document.querySelector('#save-api-base');
const settingsStatus = document.querySelector('#settings-status');

let apiBase = DEFAULT_API_BASE;
let workbench = createWorkbenchClient(apiBase);

// Active UI state
let detailState = null;
let batchState = null;
let quickRegisterModelsLoaded = false;

function setStatus(message, tone = 'info') {
  statusBanner.textContent = message;
  statusBanner.dataset.tone = tone;
}

function setInlineNote(el, message, { error = false, tone = '' } = {}) {
  if (!message) {
    el.hidden = true;
    el.textContent = '';
    delete el.dataset.error;
    delete el.dataset.tone;
    return;
  }
  el.textContent = message;
  el.dataset.error = String(error);
  if (tone) {
    el.dataset.tone = tone;
  } else {
    delete el.dataset.tone;
  }
  el.hidden = false;
}

function formatMetric(value) {
  return value === null || value === undefined ? '—' : Number(value).toLocaleString('zh-CN');
}

function formatPrice(value) {
  return value === null || value === undefined ? '未识别' : `¥${Number(value).toFixed(2)}`;
}

function formatEvidence(evidence) {
  if (!evidence) return '未捕捉到指标片段';
  const parts = [];
  if (evidence.views) parts.push(`浏览「${evidence.views}」`);
  if (evidence.wants) parts.push(`想要「${evidence.wants}」`);
  if (evidence.price) parts.push(`价格「${evidence.price}」`);
  return parts.length > 0 ? parts.join(' · ') : '未捕捉到具体指标片段';
}

function effectiveBaseline(trialCtx) {
  if (!trialCtx) return null;
  const today = trialCtx.todayRecord;
  const prev = trialCtx.latestPreviousRecord;
  const todayHasMetric =
    Boolean(today) &&
    ((today.views !== null && today.views !== undefined) ||
      (today.wants !== null && today.wants !== undefined));
  if (todayHasMetric) {
    return {
      date: today.date,
      views: today.views ?? prev?.views ?? null,
      wants: today.wants ?? prev?.wants ?? null,
    };
  }
  if (prev) {
    return {
      date: prev.date,
      views: prev.views ?? null,
      wants: prev.wants ?? null,
    };
  }
  return null;
}

function applyTrialBadge(badgeEl, trialCtx) {
  if (!trialCtx?.windowLabel) {
    badgeEl.hidden = true;
    return;
  }
  badgeEl.textContent = trialCtx.windowLabel;
  if (trialCtx.inWindow) {
    delete badgeEl.dataset.tone;
  } else if (trialCtx.isBeforePublish) {
    badgeEl.dataset.tone = 'warn';
  } else {
    badgeEl.dataset.tone = 'muted';
  }
  badgeEl.hidden = false;
}

function renderBaselineStrip(container, todayDate, trialCtx) {
  container.replaceChildren();
  const todayLine = document.createElement('div');
  if (trialCtx.todayRecord) {
    const label = document.createElement('strong');
    label.textContent = `今日已有（${todayDate}）：`;
    todayLine.append(
      label,
      `浏览 ${formatMetric(trialCtx.todayRecord.views)} / 想要 ${formatMetric(trialCtx.todayRecord.wants)} / 咨询 ${formatMetric(trialCtx.todayRecord.new_qualified_buyers)}`
    );
  } else {
    todayLine.textContent = `今日（${todayDate}）暂无记录`;
  }

  const prevLine = document.createElement('div');
  if (trialCtx.latestPreviousRecord) {
    const prev = trialCtx.latestPreviousRecord;
    prevLine.textContent = `上次记录（${prev.date}）：浏览 ${formatMetric(prev.views)} / 想要 ${formatMetric(prev.wants)}`;
  } else {
    prevLine.textContent = '历史基线：暂无更早记录';
  }

  container.append(todayLine, prevLine);
}

function renderAlertList(container, heading, warnings) {
  container.replaceChildren();
  if (!warnings || warnings.length === 0) {
    container.hidden = true;
    return;
  }
  const title = document.createElement('strong');
  title.textContent = heading;
  const list = document.createElement('ul');
  for (const warning of warnings) {
    const li = document.createElement('li');
    li.textContent = warning;
    list.append(li);
  }
  container.append(title, list);
  container.hidden = false;
}

function openWorkbenchDrafts() {
  const url = `${apiBase}/drafts`;
  if (chrome?.tabs?.create) {
    chrome.tabs.create({ url });
  } else {
    window.open(url, '_blank', 'noopener');
  }
}

function resetViews() {
  detailState = null;
  batchState = null;
  quickRegisterModelsLoaded = false;

  detailSection.hidden = true;
  detailTrialBadge.hidden = true;
  detailFallbackWarn.hidden = true;
  detailMatchedPanel.hidden = true;
  detailUnregisteredPanel.hidden = true;
  detailRegression.hidden = true;
  detailRegression.replaceChildren();
  detailBaseline.replaceChildren();
  syncDetailButton.disabled = true;
  inputViews.value = '';
  inputWants.value = '';
  inputInquiries.value = '';
  quickRegisterDetails.open = false;
  setInlineNote(quickRegisterStatus, '');

  batchSection.hidden = true;
  batchToolbar.hidden = true;
  batchEmptyMatched.hidden = true;
  syncBatchButton.hidden = true;
  syncBatchButton.disabled = true;
  batchUnmatchedDetails.hidden = true;
  batchUnmatchedDetails.open = false;
  batchList.replaceChildren();
  batchUnmatchedList.replaceChildren();
}

// ---------- Settings (chrome.storage.local + optional_host_permissions) ----------

async function loadSavedApiBase() {
  try {
    const stored = await chrome?.storage?.local?.get?.(STORAGE_KEY_API_BASE);
    const saved = stored?.[STORAGE_KEY_API_BASE];
    if (saved) {
      apiBase = normalizeApiBase(saved);
    } else {
      apiBase = DEFAULT_API_BASE;
    }
  } catch {
    apiBase = DEFAULT_API_BASE;
  }
  workbench = createWorkbenchClient(apiBase);
  apiBaseInput.value = apiBase;
}

saveApiBaseButton.addEventListener('click', async () => {
  setInlineNote(settingsStatus, '');
  let normalized;
  try {
    normalized = normalizeApiBase(apiBaseInput.value);
  } catch (error) {
    setInlineNote(settingsStatus, error instanceof Error ? error.message : String(error), {
      error: true,
    });
    return;
  }

  saveApiBaseButton.disabled = true;
  try {
    if (normalized !== DEFAULT_API_BASE && chrome?.permissions?.request) {
      const originPattern = `${normalized}/*`;
      const granted = await chrome.permissions.request({ origins: [originPattern] });
      if (!granted) {
        setInlineNote(settingsStatus, `未授予 ${normalized} 的访问权限，未保存更改。`, {
          error: true,
        });
        return;
      }
    }

    if (chrome?.storage?.local?.set) {
      await chrome.storage.local.set({ [STORAGE_KEY_API_BASE]: normalized });
    }
    apiBase = normalized;
    apiBaseInput.value = normalized;
    workbench = createWorkbenchClient(apiBase);
    setInlineNote(settingsStatus, `已保存本机地址：${normalized}`, { tone: 'success' });
  } catch (error) {
    setInlineNote(settingsStatus, error instanceof Error ? error.message : String(error), {
      error: true,
    });
  } finally {
    saveApiBaseButton.disabled = false;
  }
});

// ---------- Stage 1: Detail page mode ----------

function parseDetailInputs() {
  const views = parseOptionalMetricInput(inputViews.value);
  const wants = parseOptionalMetricInput(inputWants.value);
  const newQualifiedBuyers = parseOptionalMetricInput(inputInquiries.value);
  return { views, wants, new_qualified_buyers: newQualifiedBuyers };
}

function evaluateDetailState({ markDirty = false } = {}) {
  if (!detailState?.publication) return;
  if (markDirty) {
    detailState.synced = false;
  }

  let parsed;
  try {
    parsed = parseDetailInputs();
  } catch (error) {
    detailRegression.hidden = true;
    syncDetailButton.disabled = true;
    setStatus(error instanceof Error ? error.message : String(error), 'error');
    return;
  }

  const baseline = effectiveBaseline(detailState.trialCtx);
  const warnings = detectMetricRegressions({ views: parsed.views, wants: parsed.wants }, baseline);
  renderAlertList(detailRegression, '数值回退提示（请确认未误读）：', warnings);

  const hasAnyValue =
    parsed.views !== null || parsed.wants !== null || parsed.new_qualified_buyers !== null;
  syncDetailButton.disabled = detailState.synced || !hasAnyValue;

  if (!detailState.synced && statusBanner.dataset.tone === 'error') {
    setStatus('请核对下方数值，再确认同步。', 'info');
  }
}

async function enterMatchedDetailMode(item, publication) {
  detailPublication.textContent = `${publication.model_name} · ${publication.draft_title_snapshot}`;
  detailUnregisteredPanel.hidden = true;

  const dailyResults = await workbench.getDailyResults(publication.id);
  const todayDate = dateInTimezone(publication.timezone || dailyResults.timezone);
  const trialCtx = computeTrialContext(publication, dailyResults, todayDate);

  detailState = {
    item,
    publication,
    dailyResults,
    todayDate,
    trialCtx,
    synced: false,
  };

  applyTrialBadge(detailTrialBadge, trialCtx);
  renderBaselineStrip(detailBaseline, todayDate, trialCtx);

  inputViews.value = item.views !== null && item.views !== undefined ? String(item.views) : '';
  inputWants.value = item.wants !== null && item.wants !== undefined ? String(item.wants) : '';
  const existingInquiries = trialCtx.todayRecord?.new_qualified_buyers;
  inputInquiries.value =
    existingInquiries !== null && existingInquiries !== undefined ? String(existingInquiries) : '';

  detailMatchedPanel.hidden = false;
  evaluateDetailState();
}

async function renderDetailMode(item, publications) {
  detailTitle.textContent = item.title || '未识别标题';
  detailItemId.textContent = item.item_id || '—';
  detailPrice.textContent = formatPrice(item.price);
  detailEvidence.textContent = formatEvidence(item.evidence);
  detailFallbackWarn.hidden = item.evidence?.scope !== 'fallback';

  const matched = publications.find((pub) => pub.item_id === item.item_id) ?? null;
  detailSection.hidden = false;

  if (matched) {
    await enterMatchedDetailMode(item, matched);
    const hasMetrics = item.views !== null || item.wants !== null;
    setStatus(
      hasMetrics
        ? '已匹配工作台商品，请核对指标（可补充有效咨询）后同步。'
        : '页面暂未识别出浏览/想要数，可手动输入或直接补录今日新增有效咨询。',
      hasMetrics ? 'info' : 'warn'
    );
  } else {
    detailState = { item, publication: null };
    detailTrialBadge.hidden = true;
    detailPublication.textContent = '尚未登记';
    detailMatchedPanel.hidden = true;
    detailUnregisteredPanel.hidden = false;
    setStatus('该商品尚未在工作台登记，可在下方快捷登记或前往工作台绑定。', 'warn');
  }
}

for (const inputEl of [inputViews, inputWants, inputInquiries]) {
  inputEl.addEventListener('input', () => {
    evaluateDetailState({ markDirty: true });
  });
}

syncDetailButton.addEventListener('click', async () => {
  if (!detailState?.publication) return;
  let parsed;
  try {
    parsed = parseDetailInputs();
  } catch (error) {
    setStatus(error instanceof Error ? error.message : String(error), 'error');
    return;
  }

  syncDetailButton.disabled = true;
  setStatus('正在同步今日指标到本机…', 'info');

  try {
    const existing = detailState.trialCtx.todayRecord;
    const payload = buildDailyResultPayload(
      {
        views: parsed.views ?? existing?.views ?? null,
        wants: parsed.wants ?? existing?.wants ?? null,
        new_qualified_buyers: parsed.new_qualified_buyers ?? existing?.new_qualified_buyers ?? null,
      },
      existing
    );

    await workbench.upsertDailyResult(detailState.publication.id, detailState.todayDate, payload);

    // Refresh baseline so subsequent edits compare against saved state
    const refreshed = await workbench.getDailyResults(detailState.publication.id);
    const refreshedCtx = computeTrialContext(
      detailState.publication,
      refreshed,
      detailState.todayDate
    );
    detailState.dailyResults = refreshed;
    detailState.trialCtx = refreshedCtx;
    detailState.synced = true;

    applyTrialBadge(detailTrialBadge, refreshedCtx);
    renderBaselineStrip(detailBaseline, detailState.todayDate, refreshedCtx);
    evaluateDetailState();

    setStatus(
      `已同步 ${detailState.todayDate}：浏览 ${formatMetric(payload.views)} / 想要 ${formatMetric(payload.wants)} / 咨询 ${formatMetric(payload.new_qualified_buyers)}。修改任意数值可再次同步。`,
      'success'
    );
  } catch (error) {
    setStatus(error instanceof Error ? error.message : String(error), 'error');
    syncDetailButton.disabled = false;
  }
});

// ---------- Stage 1: Inline Quick Registration ----------

openWorkbenchDetailButton.addEventListener('click', openWorkbenchDrafts);
openWorkbenchBatchButton.addEventListener('click', openWorkbenchDrafts);

function populateSelect(selectEl, options, emptyLabel) {
  selectEl.replaceChildren();
  if (options.length === 0) {
    const opt = document.createElement('option');
    opt.value = '';
    opt.textContent = emptyLabel;
    selectEl.append(opt);
    selectEl.disabled = true;
    return;
  }
  for (const { value, label } of options) {
    const opt = document.createElement('option');
    opt.value = value;
    opt.textContent = label;
    selectEl.append(opt);
  }
  selectEl.disabled = false;
}

async function loadDraftsForModel(modelId) {
  quickRegisterSubmitButton.disabled = true;
  if (!modelId) {
    populateSelect(registerDraftSelect, [], '请先选择模型');
    return;
  }
  populateSelect(registerDraftSelect, [], '加载草稿列表中…');
  setInlineNote(quickRegisterStatus, '');
  try {
    const { items: drafts } = await workbench.listModelDrafts(modelId);
    const options = drafts
      .map((draft) => {
        const revId = draft.latest_revision_id || draft.revision_id || '';
        const label = draft.version_label ? `${draft.version_label} · ${draft.title}` : draft.title;
        return { value: revId, label };
      })
      .filter((opt) => opt.value);

    populateSelect(registerDraftSelect, options, '该模型暂无草稿，请先在工作台生成');
    quickRegisterSubmitButton.disabled = options.length === 0;
  } catch (error) {
    populateSelect(registerDraftSelect, [], '加载草稿失败');
    setInlineNote(quickRegisterStatus, error instanceof Error ? error.message : String(error), {
      error: true,
    });
  }
}

quickRegisterDetails.addEventListener('toggle', async () => {
  if (!quickRegisterDetails.open || quickRegisterModelsLoaded) return;
  quickRegisterSubmitButton.disabled = true;
  populateSelect(registerModelSelect, [], '加载模型列表中…');
  populateSelect(registerDraftSelect, [], '请先选择模型');
  setInlineNote(quickRegisterStatus, '');

  try {
    const { items: models } = await workbench.listModels();
    quickRegisterModelsLoaded = true;
    const options = models.map((model) => ({
      value: String(model.id),
      label: model.name,
    }));
    populateSelect(registerModelSelect, options, '工作台暂无模型，请先前往工作台创建');
    if (options.length > 0) {
      await loadDraftsForModel(options[0].value);
    }
  } catch (error) {
    populateSelect(registerModelSelect, [], '加载模型失败');
    setInlineNote(quickRegisterStatus, error instanceof Error ? error.message : String(error), {
      error: true,
    });
  }
});

registerModelSelect.addEventListener('change', () => {
  loadDraftsForModel(registerModelSelect.value);
});

registerDraftSelect.addEventListener('change', () => {
  quickRegisterSubmitButton.disabled = !registerDraftSelect.value;
});

quickRegisterSubmitButton.addEventListener('click', async () => {
  if (!detailState?.item) return;
  const draftRevisionId = registerDraftSelect.value;
  if (!draftRevisionId) return;

  quickRegisterSubmitButton.disabled = true;
  setInlineNote(quickRegisterStatus, '正在提交登记…');
  try {
    const created = await workbench.registerPublication({
      draft_revision_id: draftRevisionId,
      listing_url: detailState.item.url,
      published_at: new Date().toISOString(),
    });
    setInlineNote(quickRegisterStatus, '');
    await enterMatchedDetailMode(detailState.item, created);
    setStatus(`已登记为「${created.model_name}」，请核对下方指标并同步。`, 'success');
  } catch (error) {
    setInlineNote(quickRegisterStatus, error instanceof Error ? error.message : String(error), {
      error: true,
    });
    quickRegisterSubmitButton.disabled = false;
  }
});

// ---------- Stage 2: "我的发布" Batch List Mode ----------

function parseRowInputs(row) {
  const views = parseOptionalMetricInput(row.inputs.views.value);
  const wants = parseOptionalMetricInput(row.inputs.wants.value);
  const newQualifiedBuyers = parseOptionalMetricInput(row.inputs.inquiries.value);
  return { views, wants, new_qualified_buyers: newQualifiedBuyers };
}

function updateBatchSummaryControls() {
  if (!batchState) return;
  const checkedRows = batchState.rows.filter((r) => Boolean(r.checkbox?.checked) && !r.loadError);
  const count = checkedRows.length;
  syncBatchButton.textContent = `确认并批量同步已选 (${count})`;
  syncBatchButton.disabled = count === 0;
  batchSelectedHint.textContent = `已选 ${count} / ${batchState.rows.length} 条`;
}

function evaluateBatchRow(row, { markDirty = false } = {}) {
  if (markDirty && row.statusEl.dataset.state === 'synced') {
    row.statusEl.textContent = '已修改，待同步';
    delete row.statusEl.dataset.state;
  }
  row.cardEl.dataset.checked = String(row.checkbox.checked);

  let parsed;
  try {
    parsed = parseRowInputs(row);
    row.parseError = null;
  } catch (error) {
    row.parseError = error instanceof Error ? error.message : String(error);
    row.warnEl.textContent = row.parseError;
    row.warnEl.hidden = false;
    updateBatchSummaryControls();
    return;
  }

  const baseline = effectiveBaseline(row.trialCtx);
  const warnings = detectMetricRegressions({ views: parsed.views, wants: parsed.wants }, baseline);
  row.regressions = warnings;

  if (warnings.length > 0) {
    row.warnEl.textContent = `回退提示：${warnings.join('；')}`;
    row.warnEl.hidden = false;
  } else {
    row.warnEl.textContent = '';
    row.warnEl.hidden = true;
  }

  updateBatchSummaryControls();
}

function buildMiniField(labelText, initialValue, placeholder) {
  const label = document.createElement('label');
  label.className = 'mini-field';
  const span = document.createElement('span');
  span.textContent = labelText;
  const input = document.createElement('input');
  input.type = 'number';
  input.min = '0';
  input.step = '1';
  input.inputMode = 'numeric';
  input.placeholder = placeholder;
  input.value =
    initialValue !== null && initialValue !== undefined ? String(initialValue) : '';
  label.append(span, input);
  return { label, input };
}

function formatRowBaseline(todayDate, trialCtx) {
  if (!trialCtx) return '基线读取失败';
  const parts = [];
  if (trialCtx.todayRecord) {
    parts.push(
      `今日已有：浏览 ${formatMetric(trialCtx.todayRecord.views)} / 想要 ${formatMetric(trialCtx.todayRecord.wants)} / 咨询 ${formatMetric(trialCtx.todayRecord.new_qualified_buyers)}`
    );
  }
  if (trialCtx.latestPreviousRecord) {
    parts.push(
      `上次：浏览 ${formatMetric(trialCtx.latestPreviousRecord.views)} / 想要 ${formatMetric(trialCtx.latestPreviousRecord.wants)}`
    );
  }
  if (parts.length === 0) return `今日（${todayDate}）暂无记录`;
  return parts.join(' · ');
}

function createBatchRowElement(row) {
  const card = document.createElement('article');
  card.className = 'batch-card';

  const top = document.createElement('div');
  top.className = 'batch-card-top';

  const checkbox = document.createElement('input');
  checkbox.type = 'checkbox';
  checkbox.disabled = Boolean(row.loadError);
  checkbox.setAttribute(
    'aria-label',
    `选择同步 ${row.extracted.title || row.publication.draft_title_snapshot}`
  );

  const info = document.createElement('div');
  info.className = 'batch-card-info';

  const title = document.createElement('div');
  title.className = 'batch-card-title';
  title.textContent = row.extracted.title || row.publication.draft_title_snapshot;

  const meta = document.createElement('div');
  meta.className = 'batch-card-meta';

  const idSpan = document.createElement('span');
  idSpan.className = 'mono';
  idSpan.textContent = `ID ${row.extracted.item_id}`;
  meta.append(idSpan);

  const modelSpan = document.createElement('span');
  modelSpan.textContent = row.publication.model_name;
  meta.append(modelSpan);

  if (row.extracted.status_hint) {
    const statusBadge = document.createElement('span');
    statusBadge.className = 'badge';
    statusBadge.dataset.tone = row.extracted.status_hint === '在售' ? '' : 'muted';
    statusBadge.textContent = row.extracted.status_hint;
    meta.append(statusBadge);
  }

  if (row.trialCtx) {
    const trialBadge = document.createElement('span');
    trialBadge.className = 'badge';
    applyTrialBadge(trialBadge, row.trialCtx);
    meta.append(trialBadge);
  }

  info.append(title, meta);
  top.append(checkbox, info);

  const baselineEl = document.createElement('div');
  baselineEl.className = 'batch-card-baseline';
  baselineEl.textContent = row.loadError
    ? `读取历史记录失败：${row.loadError}`
    : formatRowBaseline(row.todayDate, row.trialCtx);

  const inputsWrap = document.createElement('div');
  inputsWrap.className = 'batch-inputs';

  const viewsField = buildMiniField('浏览', row.extracted.views, '留空保留');
  const wantsField = buildMiniField('想要', row.extracted.wants, '留空保留');
  const inquiriesField = buildMiniField(
    '咨询',
    row.trialCtx?.todayRecord?.new_qualified_buyers ?? null,
    '留空保留'
  );
  inputsWrap.append(viewsField.label, wantsField.label, inquiriesField.label);

  const warnEl = document.createElement('div');
  warnEl.className = 'batch-card-warn';
  warnEl.hidden = true;

  const statusEl = document.createElement('div');
  statusEl.className = 'batch-card-status';
  if (row.loadError) {
    statusEl.textContent = row.loadError;
    statusEl.dataset.state = 'error';
  }

  card.append(top, baselineEl, inputsWrap, warnEl, statusEl);

  row.cardEl = card;
  row.checkbox = checkbox;
  row.baselineEl = baselineEl;
  row.inputs = {
    views: viewsField.input,
    wants: wantsField.input,
    inquiries: inquiriesField.input,
  };
  row.warnEl = warnEl;
  row.statusEl = statusEl;

  const baseline = effectiveBaseline(row.trialCtx);
  const initialWarnings = detectMetricRegressions(
    { views: row.extracted.views, wants: row.extracted.wants },
    baseline
  );
  const hasRecognizedMetrics = row.extracted.views !== null || row.extracted.wants !== null;
  checkbox.checked = !row.loadError && hasRecognizedMetrics && initialWarnings.length === 0;

  checkbox.addEventListener('change', () => {
    card.dataset.checked = String(checkbox.checked);
    updateBatchSummaryControls();
  });

  for (const input of [viewsField.input, wantsField.input, inquiriesField.input]) {
    input.disabled = Boolean(row.loadError);
    input.addEventListener('input', () => {
      evaluateBatchRow(row, { markDirty: true });
    });
  }

  evaluateBatchRow(row);
  return card;
}

async function renderBatchMode(extractedItems, publications) {
  const { matched, unmatched } = matchListItemsToPublications(extractedItems, publications);

  batchSummary.textContent = `列表页识别 ${extractedItems.length} 条 · 已登记 ${matched.length} 条 · 未登记 ${unmatched.length} 条`;

  const rowPromises = matched.map(async ({ extracted, publication }) => {
    try {
      const dailyResults = await workbench.getDailyResults(publication.id);
      const todayDate = dateInTimezone(publication.timezone || dailyResults.timezone);
      const trialCtx = computeTrialContext(publication, dailyResults, todayDate);
      return {
        extracted,
        publication,
        dailyResults,
        todayDate,
        trialCtx,
        loadError: null,
        regressions: [],
        parseError: null,
      };
    } catch (error) {
      return {
        extracted,
        publication,
        dailyResults: null,
        todayDate: dateInTimezone(publication.timezone),
        trialCtx: null,
        loadError: error instanceof Error ? error.message : String(error),
        regressions: [],
        parseError: null,
      };
    }
  });

  const rows = await Promise.all(rowPromises);

  batchList.replaceChildren();
  if (rows.length > 0) {
    for (const row of rows) {
      batchList.append(createBatchRowElement(row));
    }
    batchState = { rows, unmatched };
    batchToolbar.hidden = false;
    batchEmptyMatched.hidden = true;
    syncBatchButton.hidden = false;
    updateBatchSummaryControls();
  } else {
    batchState = { rows, unmatched };
    batchToolbar.hidden = true;
    batchEmptyMatched.hidden = false;
    syncBatchButton.hidden = true;
  }

  batchUnmatchedList.replaceChildren();
  if (unmatched.length > 0) {
    batchUnmatchedSummary.textContent = `未登记商品 (${unmatched.length})`;
    for (const item of unmatched) {
      const li = document.createElement('li');
      li.className = 'unmatched-item';

      const titleDiv = document.createElement('div');
      titleDiv.className = 'unmatched-item-title';
      titleDiv.textContent = item.title || '未识别标题';

      const metaDiv = document.createElement('div');
      metaDiv.className = 'unmatched-item-meta';
      const bits = [`ID ${item.item_id}`];
      if (item.price !== null && item.price !== undefined) bits.push(formatPrice(item.price));
      if (item.views !== null && item.views !== undefined) bits.push(`浏览 ${formatMetric(item.views)}`);
      if (item.wants !== null && item.wants !== undefined) bits.push(`想要 ${formatMetric(item.wants)}`);
      if (item.status_hint) bits.push(item.status_hint);
      metaDiv.textContent = bits.join(' · ');

      li.append(titleDiv, metaDiv);
      batchUnmatchedList.append(li);
    }
    batchUnmatchedDetails.hidden = false;
  } else {
    batchUnmatchedDetails.hidden = true;
  }

  batchSection.hidden = false;
  setStatus(
    rows.length > 0
      ? '请核对已勾选商品的指标（含回退提醒或未识别项默认不勾选），再确认批量同步。'
      : '列表页暂未匹配到已登记商品，可展开下方未登记列表前往工作台绑定。',
    rows.length > 0 ? 'info' : 'warn'
  );
}

batchSelectAllButton.addEventListener('click', () => {
  if (!batchState) return;
  for (const row of batchState.rows) {
    if (row.loadError) continue;
    try {
      const parsed = parseRowInputs(row);
      const hasAny =
        parsed.views !== null || parsed.wants !== null || parsed.new_qualified_buyers !== null;
      row.checkbox.checked = hasAny && row.regressions.length === 0;
    } catch {
      row.checkbox.checked = false;
    }
    row.cardEl.dataset.checked = String(row.checkbox.checked);
  }
  updateBatchSummaryControls();
});

batchClearAllButton.addEventListener('click', () => {
  if (!batchState) return;
  for (const row of batchState.rows) {
    row.checkbox.checked = false;
    row.cardEl.dataset.checked = 'false';
  }
  updateBatchSummaryControls();
});

syncBatchButton.addEventListener('click', async () => {
  if (!batchState) return;
  const selected = batchState.rows.filter((r) => r.checkbox.checked && !r.loadError);
  if (selected.length === 0) return;

  syncBatchButton.disabled = true;
  readButton.disabled = true;
  setStatus(`正在批量同步 ${selected.length} 条商品…`, 'info');

  let successCount = 0;
  let failCount = 0;

  for (const row of selected) {
    row.statusEl.textContent = '同步中…';
    row.statusEl.dataset.state = 'syncing';

    try {
      const parsed = parseRowInputs(row);
      const hasAny =
        parsed.views !== null || parsed.wants !== null || parsed.new_qualified_buyers !== null;
      if (!hasAny) {
        throw new Error('浏览、想要和咨询均为空，已跳过');
      }

      const existing = row.trialCtx?.todayRecord ?? null;
      const payload = buildDailyResultPayload(
        {
          views: parsed.views ?? existing?.views ?? null,
          wants: parsed.wants ?? existing?.wants ?? null,
          new_qualified_buyers: parsed.new_qualified_buyers ?? existing?.new_qualified_buyers ?? null,
        },
        existing
      );

      await workbench.upsertDailyResult(row.publication.id, row.todayDate, payload);

      const refreshed = await workbench.getDailyResults(row.publication.id);
      row.dailyResults = refreshed;
      row.trialCtx = computeTrialContext(row.publication, refreshed, row.todayDate);
      row.baselineEl.textContent = formatRowBaseline(row.todayDate, row.trialCtx);
      row.statusEl.textContent = '已同步';
      row.statusEl.dataset.state = 'synced';
      evaluateBatchRow(row);
      successCount += 1;
    } catch (error) {
      row.statusEl.textContent = error instanceof Error ? error.message : String(error);
      row.statusEl.dataset.state = 'error';
      failCount += 1;
    }
  }

  readButton.disabled = false;
  updateBatchSummaryControls();

  if (failCount === 0) {
    setStatus(`批量同步完成：已成功同步 ${successCount} 条商品的今日指标。`, 'success');
  } else {
    setStatus(`批量同步完成：成功 ${successCount} 条，失败 ${failCount} 条，请查看卡片提示。`, 'warn');
  }
});

// ---------- Main entry: Read Current Page ----------

readButton.addEventListener('click', async () => {
  readButton.disabled = true;
  resetViews();
  setStatus('正在读取当前页面…', 'info');

  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab?.id || !tab.url) {
      throw new Error('无法读取当前浏览器标签页。');
    }

    const urlCheck = isSupportedXianyuTabUrl(tab.url);
    if (!urlCheck.ok) {
      setStatus(urlCheck.error, 'warn');
      return;
    }

    const executed = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: extractVisiblePage,
    });
    const result = executed?.[0]?.result;
    if (!result) {
      throw new Error('未能读取当前页面信息，请刷新页面后重试。');
    }
    if (!result.ok) {
      setStatus(result.error || '当前页面无法识别商品信息。', 'warn');
      return;
    }

    if (result.page_type === 'search_results' || result.page_type === 'seller_listings') {
      const saved = await saveCurrentMarketPage(result, workbench);
      setStatus(`已保存 ${saved.item_count} 条同行观测，可在上方查看。`, 'success');
      return;
    }

    setStatus('正在连接本机 FishCompass 匹配已登记商品…', 'info');
    const { items: publications } = await workbench.listPublications();

    if (result.page_type === 'detail') {
      await renderDetailMode(result.item, publications);
    } else if (result.page_type === 'my_listings') {
      await renderBatchMode(result.items, publications);
    } else {
      setStatus('暂不支持当前页面类型。', 'warn');
    }
  } catch (error) {
    setStatus(error instanceof Error ? error.message : String(error), 'error');
  } finally {
    readButton.disabled = false;
  }
});

loadSavedApiBase();

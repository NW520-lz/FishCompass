<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import {
  CalendarClock,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  Eye,
  History,
  Plus,
  RefreshCw,
  Save,
  Trash2,
  Upload,
} from 'lucide-vue-next';
import { api, pollJobV1 } from '@/api/client';
import { useToast } from '@/composables/useToast';
import {
  categoryLabel,
  datasetLabel,
  fenToYuan,
  formatApiError,
  formatUtcDisplay,
  getMissingOfferLabels,
  integrationLabel,
  jobStatusMeta,
  runStatusMeta,
  toLocalDateTimeInput,
} from '@/utils/format';
import type {
  CaptureRunV1,
  CaptureScheduleUpdateV1,
  CaptureScheduleV1,
  CaptureSourceV1,
  Dataset,
  IntegrationStatus,
  ModelCategoryV1,
  ModelCreateV1,
  ModelOfferResponseV1,
  ModelOfferV1,
  ModelPatchV1,
  ModelV1,
  ObservationV1,
  V1Job,
} from '@/types/api';
import MetricValue from '@/components/MetricValue.vue';

const emit = defineEmits<{
  'status-changed': [];
}>();

const route = useRoute();
const router = useRouter();
const { push } = useToast();

type TabKey = 'models' | 'collection' | 'products';
const activeTab = ref<TabKey>('models');

watch(
  () => route.query.tab,
  (tab) => {
    if (tab === 'collection' || tab === 'products' || tab === 'models') {
      activeTab.value = tab;
    }
  },
  { immediate: true }
);

function setTab(tab: TabKey) {
  activeTab.value = tab;
  void router.replace({ path: '/models', query: { tab } });
  if (tab === 'models') {
    void refreshModelsTab();
  }
}

// --- Models State ---
const models = ref<ModelV1[]>([]);
const editingModelId = ref<string | null>(null);
const offerSectionOpen = ref(false);
const offerLoading = ref(false);
const currentOfferMeta = ref<ModelOfferResponseV1 | null>(null);
const modelForm = reactive({
  name: '',
  category: 'llm' as ModelCategoryV1 | 'other',
  aliasesText: '',
  keywordsText: '',
  monitoring_enabled: false,
  integration_status: 'not_connected' as IntegrationStatus,
  capabilitiesText: '',
  priceYuanText: '',
  billing_unit: '',
  delivery_method: '',
  usage_limits: '',
  after_sales: '',
  publication_requirements_confirmed: false,
});

const editingModel = computed(
  () => (editingModelId.value ? models.value.find((m) => m.id === editingModelId.value) ?? null : null)
);

const currentOfferDraft = computed<ModelOfferV1>(() => ({
  capabilities: splitCommaTerms(modelForm.capabilitiesText),
  price_fen: (() => {
    const trimmed = String(modelForm.priceYuanText ?? '').trim();
    if (!trimmed) return null;
    const parsed = Number(trimmed);
    return Number.isFinite(parsed) && parsed >= 0 ? Math.round(parsed * 100) : null;
  })(),
  billing_unit: modelForm.billing_unit.trim(),
  delivery_method: modelForm.delivery_method.trim(),
  usage_limits: modelForm.usage_limits.trim(),
  after_sales: modelForm.after_sales.trim(),
  publication_requirements_confirmed: modelForm.publication_requirements_confirmed,
}));

const missingOfferLabels = computed(() => getMissingOfferLabels(currentOfferDraft.value));

// --- Pinned Model Evidence State ---
const evidenceDataset = ref<Dataset>('market');
const evidenceRuns = ref<CaptureRunV1[]>([]);
const selectedEvidenceModelId = ref<string | null>(null);
const selectedEvidenceRunId = ref<string>('');
const evidenceItems = ref<ObservationV1[]>([]);
const evidenceNextCursor = ref<string | null>(null);
const evidenceLoading = ref(false);
const evidenceError = ref('');

const selectedEvidenceModel = computed(
  () => models.value.find((m) => m.id === selectedEvidenceModelId.value) ?? null
);
const selectedEvidenceRun = computed(
  () => evidenceRuns.value.find((r) => r.id === selectedEvidenceRunId.value) ?? null
);
const hasSucceededEvidenceRun = computed(() =>
  evidenceRuns.value.some((run) => run.status === 'succeeded')
);

function splitCommaTerms(raw: string): string[] {
  return raw
    .split(/[,，\n]/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function resetModelForm() {
  editingModelId.value = null;
  offerSectionOpen.value = false;
  offerLoading.value = false;
  currentOfferMeta.value = null;
  modelForm.name = '';
  modelForm.category = 'llm';
  modelForm.aliasesText = '';
  modelForm.keywordsText = '';
  modelForm.monitoring_enabled = false;
  modelForm.integration_status = 'not_connected';
  modelForm.capabilitiesText = '';
  modelForm.priceYuanText = '';
  modelForm.billing_unit = '';
  modelForm.delivery_method = '';
  modelForm.usage_limits = '';
  modelForm.after_sales = '';
  modelForm.publication_requirements_confirmed = false;
}

async function editModel(m: ModelV1) {
  editingModelId.value = m.id;
  modelForm.name = m.name;
  modelForm.category = m.category;
  modelForm.aliasesText = m.aliases.join(', ');
  modelForm.keywordsText = m.keywords.join(', ');
  modelForm.monitoring_enabled = m.monitoring_enabled;
  modelForm.integration_status = m.integration_status;
  modelForm.capabilitiesText = '';
  modelForm.priceYuanText = '';
  modelForm.billing_unit = '';
  modelForm.delivery_method = '';
  modelForm.usage_limits = '';
  modelForm.after_sales = '';
  modelForm.publication_requirements_confirmed = false;
  currentOfferMeta.value = null;
  offerSectionOpen.value = m.integration_status === 'connected';
  offerLoading.value = true;

  void selectEvidenceModel(m.id);

  try {
    const res = await api.getModelOfferV1(m.id);
    if (editingModelId.value !== m.id) return;
    currentOfferMeta.value = res;
    if (res.offer) {
      modelForm.capabilitiesText = res.offer.capabilities.join(', ');
      modelForm.priceYuanText =
        res.offer.price_fen !== null ? (res.offer.price_fen / 100).toFixed(2).replace(/\.00$/, '') : '';
      modelForm.billing_unit = res.offer.billing_unit;
      modelForm.delivery_method = res.offer.delivery_method;
      modelForm.usage_limits = res.offer.usage_limits;
      modelForm.after_sales = res.offer.after_sales;
      modelForm.publication_requirements_confirmed = res.offer.publication_requirements_confirmed;
      offerSectionOpen.value = true;
    }
  } catch (err) {
    push(formatApiError(err, '读取模型交付方案失败'), 'error');
  } finally {
    offerLoading.value = false;
  }
}

async function refreshEvidenceRuns(preferAutoDataset = false) {
  const runsRes = await api.getCaptureRunsV1(evidenceDataset.value);
  if (preferAutoDataset && !runsRes.items.length) {
    const fallbackDataset: Dataset = evidenceDataset.value === 'market' ? 'demo' : 'market';
    const fallbackRes = await api.getCaptureRunsV1(fallbackDataset);
    if (fallbackRes.items.length) {
      evidenceDataset.value = fallbackDataset;
      evidenceRuns.value = fallbackRes.items;
    } else {
      evidenceRuns.value = runsRes.items;
    }
  } else {
    evidenceRuns.value = runsRes.items;
  }

  if (
    selectedEvidenceRunId.value &&
    !evidenceRuns.value.some((run) => run.id === selectedEvidenceRunId.value)
  ) {
    selectedEvidenceRunId.value = '';
  }
  if (!selectedEvidenceRunId.value && !hasSucceededEvidenceRun.value) {
    const partialWithObs = evidenceRuns.value.find((run) => run.observation_count > 0);
    if (partialWithObs) {
      selectedEvidenceRunId.value = partialWithObs.id;
    }
  }
}

async function loadModelEvidence(append = false) {
  if (!selectedEvidenceModelId.value) {
    evidenceItems.value = [];
    evidenceNextCursor.value = null;
    evidenceError.value = '';
    return;
  }
  evidenceLoading.value = true;
  evidenceError.value = '';
  try {
    const res = await api.getModelEvidenceV1(selectedEvidenceModelId.value, {
      run_id: selectedEvidenceRunId.value || undefined,
      dataset: evidenceDataset.value,
      limit: 20,
      cursor: append && evidenceNextCursor.value ? evidenceNextCursor.value : undefined,
    });
    evidenceItems.value = append ? [...evidenceItems.value, ...res.items] : res.items;
    evidenceNextCursor.value = res.next_cursor;
  } catch (err) {
    evidenceError.value = formatApiError(err, '加载模型固定证据失败');
    if (!append) {
      evidenceItems.value = [];
      evidenceNextCursor.value = null;
    }
  } finally {
    evidenceLoading.value = false;
  }
}

async function selectEvidenceModel(modelId: string) {
  selectedEvidenceModelId.value = modelId;
  try {
    await refreshEvidenceRuns(false);
    await loadModelEvidence(false);
  } catch (err) {
    evidenceError.value = formatApiError(err, '加载模型固定证据失败');
  }
}

async function switchEvidenceDataset(dataset: Dataset) {
  if (evidenceDataset.value === dataset) return;
  evidenceDataset.value = dataset;
  selectedEvidenceRunId.value = '';
  try {
    await refreshEvidenceRuns(false);
    await loadModelEvidence(false);
  } catch (err) {
    evidenceError.value = formatApiError(err, '切换证据分区失败');
  }
}

async function loadModelsDirectory() {
  const v1Res = await api.getModelsV1();
  models.value = v1Res.items;
  if (
    selectedEvidenceModelId.value &&
    !models.value.some((m) => m.id === selectedEvidenceModelId.value)
  ) {
    selectedEvidenceModelId.value = null;
  }
  if (!selectedEvidenceModelId.value && models.value.length) {
    selectedEvidenceModelId.value = models.value[0].id;
  }
}

async function refreshModelsTab() {
  try {
    await loadModelsDirectory();
    await refreshEvidenceRuns(false);
    await loadModelEvidence(false);
  } catch (err) {
    push(formatApiError(err, '加载模型目录失败'), 'error');
  }
}

function parseOfferPriceFen(raw: string | number): number | null {
  const trimmed = String(raw ?? '').trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed) || parsed < 0) {
    throw new Error('售价必须为非负数字（人民币元）');
  }
  return Math.round(parsed * 100);
}

async function saveModel() {
  const name = modelForm.name.trim();
  const aliases = splitCommaTerms(modelForm.aliasesText);
  const keywords = splitCommaTerms(modelForm.keywordsText);
  try {
    const priceFen = parseOfferPriceFen(modelForm.priceYuanText);
    const offerPayload: ModelOfferV1 = {
      capabilities: splitCommaTerms(modelForm.capabilitiesText),
      price_fen: priceFen,
      billing_unit: modelForm.billing_unit.trim(),
      delivery_method: modelForm.delivery_method.trim(),
      usage_limits: modelForm.usage_limits.trim(),
      after_sales: modelForm.after_sales.trim(),
      publication_requirements_confirmed: modelForm.publication_requirements_confirmed,
    };
    const shouldSaveOffer =
      Boolean(currentOfferMeta.value?.offer_revision_id) ||
      offerPayload.capabilities.length > 0 ||
      offerPayload.price_fen !== null ||
      Boolean(offerPayload.billing_unit) ||
      Boolean(offerPayload.delivery_method) ||
      Boolean(offerPayload.usage_limits) ||
      Boolean(offerPayload.after_sales) ||
      offerPayload.publication_requirements_confirmed;

    const isEditing = Boolean(editingModelId.value);
    let saved: ModelV1;
    if (editingModelId.value) {
      const patch: ModelPatchV1 = {
        name,
        aliases,
        keywords,
        monitoring_enabled: modelForm.monitoring_enabled,
        integration_status: modelForm.integration_status,
      };
      if (modelForm.category !== 'other') {
        patch.category = modelForm.category;
      }
      saved = await api.patchModelV1(editingModelId.value, patch);
    } else {
      const createPayload: ModelCreateV1 = {
        name,
        category: modelForm.category === 'other' ? 'llm' : modelForm.category,
        aliases,
        keywords,
        monitoring_enabled: modelForm.monitoring_enabled,
        integration_status: modelForm.integration_status,
      };
      saved = await api.createModelV1(createPayload);
      editingModelId.value = saved.id;
    }

    if (shouldSaveOffer) {
      await api.saveModelOfferV1(saved.id, offerPayload);
    }

    push(isEditing ? '模型配置与交付方案已更新' : '已新增监控模型', 'success');
    resetModelForm();
    await loadModelsDirectory();
    await selectEvidenceModel(saved.id);
    emit('status-changed');
  } catch (err) {
    push(formatApiError(err, '保存模型失败'), 'error');
  }
}

async function removeModel(m: ModelV1) {
  if (!window.confirm(`确定删除监控模型「${m.name}」吗？关联草稿也会被删除。`)) return;
  try {
    await api.deleteModel(Number(m.id));
    push(`已删除模型 ${m.name}`, 'info');
    if (editingModelId.value === m.id) resetModelForm();
    await loadModelsDirectory();
    await loadModelEvidence(false);
  } catch (err) {
    push(formatApiError(err, '删除失败'), 'error');
  }
}

// --- Collection & Import State ---
const KNOWN_TIMEZONES = ['Asia/Shanghai', 'UTC', 'America/Chicago'];

const captureSources = ref<CaptureSourceV1[]>([]);
const schedule = reactive<CaptureScheduleUpdateV1>({
  enabled: false,
  source_id: 'offline-day1',
  timezone: 'Asia/Shanghai',
  local_time: '09:00',
});
const scheduleMeta = ref<CaptureScheduleV1 | null>(null);
const captureJob = ref<V1Job<{ run_id?: string }> | null>(null);
const activeDataset = ref<Dataset>('market');
const runs = ref<CaptureRunV1[]>([]);
const importDataset = ref<Dataset>('market');
const importSourceLabel = ref('csv_import');
const importObservedAt = ref(toLocalDateTimeInput());
const importCoveredKeywords = ref('');
const importCoverageComplete = ref(false);
const selectedFile = ref<File | null>(null);
const fileInputRef = ref<HTMLInputElement | null>(null);
const importJob = ref<V1Job<{ run_id?: string }> | null>(null);
const busyCollection = ref(false);

const timezoneOptions = computed(() => {
  const tz = schedule.timezone.trim();
  if (tz && !KNOWN_TIMEZONES.includes(tz)) {
    return [tz, ...KNOWN_TIMEZONES];
  }
  return KNOWN_TIMEZONES;
});

async function loadCollectionTab() {
  const [sourcesRes, scheduleRes, runsRes] = await Promise.all([
    api.getCaptureSourcesV1(),
    api.getCaptureScheduleV1(),
    api.getCaptureRunsV1(activeDataset.value),
  ]);
  captureSources.value = sourcesRes.items;
  scheduleMeta.value = scheduleRes;
  schedule.enabled = scheduleRes.enabled;
  schedule.source_id = scheduleRes.source_id;
  schedule.timezone = scheduleRes.timezone;
  schedule.local_time = scheduleRes.local_time;
  runs.value = runsRes.items;
}

async function switchDataset(dataset: Dataset) {
  if (activeDataset.value === dataset) return;
  activeDataset.value = dataset;
  selectedRunId.value = null;
  itemLookupMode.value = false;
  expandedObsId.value = null;
  await Promise.all([loadCollectionTab(), loadProductsTab()]);
}

async function saveSchedule() {
  try {
    scheduleMeta.value = await api.updateCaptureScheduleV1({ ...schedule });
    push('采集调度设置已保存', 'success');
    emit('status-changed');
  } catch (err) {
    push(formatApiError(err, '保存调度设置失败'), 'error');
  }
}

async function triggerCapture(source: CaptureSourceV1) {
  if (!source.available) {
    push(source.unavailable_reason || '该采集来源当前不可用', 'error');
    return;
  }
  busyCollection.value = true;
  try {
    const { job_id } = await api.triggerCaptureRunV1({ source_id: source.id });
    captureJob.value = { id: job_id, kind: 'capture', status: 'queued', result: null, error: null };
    const finished = await pollJobV1<{ run_id?: string }>(job_id, {
      onUpdate: (job) => {
        captureJob.value = job;
      },
    });
    if (finished.status === 'failed') {
      const msg = finished.error?.message || '执行采集失败';
      push(msg, 'error');
      await loadCollectionTab();
      emit('status-changed');
      return;
    }
    const runId = finished.result?.run_id;
    push(runId ? `采集完成（批次 #${runId}）` : '采集完成', 'success');
    activeDataset.value = source.dataset;
    selectedRunId.value = runId ?? null;
    itemLookupMode.value = false;
    evidenceDataset.value = source.dataset;
    selectedEvidenceRunId.value = runId ?? '';
    await Promise.all([loadCollectionTab(), loadProductsTab(), refreshEvidenceRuns(false)]);
    await loadModelEvidence(false);
    emit('status-changed');
  } catch (err) {
    push(formatApiError(err, '执行采集失败'), 'error');
  } finally {
    busyCollection.value = false;
  }
}

function handleFilePick(evt: Event) {
  const input = evt.target as HTMLInputElement;
  selectedFile.value = input.files?.[0] || null;
  if (selectedFile.value?.name.toLowerCase().endsWith('.json')) {
    importSourceLabel.value = 'json_import';
  } else {
    importSourceLabel.value = 'csv_import';
  }
}

async function handleImportUpload() {
  if (!selectedFile.value) {
    push('请先选择 CSV 或 JSON 文件', 'error');
    return;
  }
  const sourceName = importSourceLabel.value.trim();
  if (!sourceName) {
    push('请填写数据来源标识', 'error');
    return;
  }
  const parsedTime = new Date(importObservedAt.value);
  if (!importObservedAt.value || Number.isNaN(parsedTime.getTime())) {
    push('请填写有效的观察时间', 'error');
    return;
  }

  busyCollection.value = true;
  try {
    const { job_id } = await api.submitImportV1({
      file: selectedFile.value,
      dataset: importDataset.value,
      source_name: sourceName,
      observed_at: parsedTime.toISOString(),
      covered_keywords: splitCommaTerms(importCoveredKeywords.value),
      coverage_complete: importCoverageComplete.value,
    });
    importJob.value = { id: job_id, kind: 'import', status: 'queued', result: null, error: null };
    const finished = await pollJobV1<{ run_id?: string }>(job_id, {
      onUpdate: (job) => {
        importJob.value = job;
      },
    });
    if (finished.status === 'failed') {
      const msg = finished.error?.message || '导入失败';
      push(msg, 'error');
      await loadCollectionTab();
      return;
    }
    const runId = finished.result?.run_id;
    push(runId ? `导入成功（批次 #${runId}）` : '导入成功', 'success');
    selectedFile.value = null;
    if (fileInputRef.value) {
      fileInputRef.value.value = '';
    }
    activeDataset.value = importDataset.value;
    selectedRunId.value = runId ?? null;
    itemLookupMode.value = false;
    evidenceDataset.value = importDataset.value;
    selectedEvidenceRunId.value = runId ?? '';
    await Promise.all([loadCollectionTab(), loadProductsTab(), refreshEvidenceRuns(false)]);
    await loadModelEvidence(false);
    emit('status-changed');
  } catch (err) {
    push(formatApiError(err, '导入失败'), 'error');
  } finally {
    busyCollection.value = false;
  }
}

// --- Product Samples State ---
const observations = ref<ObservationV1[]>([]);
const selectedRunId = ref<string | null>(null);
const productQuery = ref('');
const missingOnly = ref(false);
const itemLookupMode = ref(false);
const expandedObsId = ref<string | null>(null);
const observationHistories = ref<Record<string, ObservationV1[]>>({});

const filteredObservations = computed(() => {
  const qLow = productQuery.value.trim().toLowerCase();
  return observations.value.filter((obs) => {
    if (!itemLookupMode.value && qLow) {
      const haystack = `${obs.item_id} ${obs.title} ${obs.seller_id || ''} ${obs.source_name}`.toLowerCase();
      if (!haystack.includes(qLow)) return false;
    }
    if (missingOnly.value) {
      const hasMissing =
        obs.seller_id === null ||
        obs.price_fen === null ||
        obs.want_count === null ||
        obs.view_count === null;
      if (!hasMissing) return false;
    }
    return true;
  });
});

async function loadProductsTab() {
  const runsRes = await api.getCaptureRunsV1(activeDataset.value);
  runs.value = runsRes.items;
  expandedObsId.value = null;

  const trimmedQuery = productQuery.value.trim();
  if (itemLookupMode.value && trimmedQuery) {
    const res = await api.getObservationsV1({
      item_id: trimmedQuery,
      dataset: activeDataset.value,
    });
    observations.value = res.items;
    return;
  }

  const runExists =
    selectedRunId.value !== null && runs.value.some((run) => run.id === selectedRunId.value);
  if (!runExists) {
    const withObs = runs.value.find((run) => run.observation_count > 0);
    selectedRunId.value = withObs?.id ?? runs.value[0]?.id ?? null;
  }
  if (!selectedRunId.value) {
    observations.value = [];
    return;
  }
  const res = await api.getObservationsV1({
    run_id: selectedRunId.value,
    dataset: activeDataset.value,
  });
  observations.value = res.items;
}

async function handleSelectRun() {
  itemLookupMode.value = false;
  await loadProductsTab();
}

async function handleQueryObservations(crossBatch = false) {
  itemLookupMode.value = crossBatch && Boolean(productQuery.value.trim());
  await loadProductsTab();
}

async function inspectRun(run: CaptureRunV1) {
  activeDataset.value = run.dataset;
  selectedRunId.value = run.id;
  itemLookupMode.value = false;
  setTab('products');
  await loadProductsTab();
}

async function toggleSampleHistory(obs: ObservationV1) {
  if (expandedObsId.value === obs.id) {
    expandedObsId.value = null;
    return;
  }
  expandedObsId.value = obs.id;
  const res = await api.getObservationsV1({
    item_id: obs.item_id,
    dataset: obs.dataset,
  });
  observationHistories.value[obs.item_id] = res.items;
}

function applyEditModelFromQuery() {
  const editId = typeof route.query.editModelId === 'string' ? route.query.editModelId : '';
  if (!editId) return;
  const found = models.value.find((m) => m.id === editId);
  if (found && editingModelId.value !== found.id) {
    activeTab.value = 'models';
    void editModel(found);
  }
}

watch(
  () => route.query.editModelId,
  () => {
    applyEditModelFromQuery();
  }
);

onMounted(async () => {
  try {
    await loadModelsDirectory();
    applyEditModelFromQuery();
    const marketRuns = await api.getCaptureRunsV1('market');
    if (!marketRuns.items.length) {
      const demoRuns = await api.getCaptureRunsV1('demo');
      if (demoRuns.items.length) {
        activeDataset.value = 'demo';
        evidenceDataset.value = 'demo';
      }
    }
    await Promise.all([loadCollectionTab(), loadProductsTab(), refreshEvidenceRuns(false)]);
    await loadModelEvidence(false);
  } catch (err) {
    push(formatApiError(err, '加载模型与采集数据失败'), 'error');
  }
});
</script>

<template>
  <div class="stack-md">
    <header class="page-header">
      <div>
        <h1 class="page-title">模型与采集设置</h1>
        <p class="page-subtitle">
          维护模型别名/搜索词、接入状态与监控开关，并在固定批次中核对归类证据未串词；配置每日采集调度并导入、排查商品样本。
        </p>
      </div>
      <div class="tab-bar" role="tablist">
        <button
          type="button"
          class="tab-btn"
          :class="{ active: activeTab === 'models' }"
          @click="setTab('models')"
        >
          模型与监控词（{{ models.length }}）
        </button>
        <button
          type="button"
          class="tab-btn"
          :class="{ active: activeTab === 'collection' }"
          @click="setTab('collection')"
        >
          采集调度与导入
        </button>
        <button
          type="button"
          class="tab-btn"
          :class="{ active: activeTab === 'products' }"
          @click="setTab('products')"
        >
          商品样本库（{{ filteredObservations.length }}）
        </button>
      </div>
    </header>

    <!-- TAB 1: Models & Pinned Evidence -->
    <section v-if="activeTab === 'models'" class="stack-md">
      <div class="models-grid">
        <div class="panel">
          <div class="panel-header">
            <h2 class="panel-title">已登记监控模型</h2>
            <button type="button" class="btn btn-sm" @click="resetModelForm">
              <Plus :size="14" />
              新建模型
            </button>
          </div>
          <div v-if="!models.length" class="panel-body">
            <p class="muted-text">尚未添加任何模型，请在右侧表单创建，或先去机会榜加载演示数据。</p>
          </div>
          <div v-else class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>模型与归类词</th>
                  <th>分类 / 接入 / 监控</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="m in models"
                  :key="m.id"
                  :class="{ 'row-selected': m.id === selectedEvidenceModelId }"
                >
                  <td>
                    <div class="row-wrap">
                      <strong>{{ m.name }}</strong>
                      <span class="badge badge-neutral">
                        {{ categoryLabel(m.category) }}
                      </span>
                    </div>
                    <div class="muted-text" style="margin-top: 4px">
                      别名（识别用）：{{ m.aliases.join(' / ') || '无' }}
                    </div>
                    <div class="muted-text" style="margin-top: 2px">
                      搜索词（采样用）：{{ m.keywords.join(' / ') || '无' }}
                    </div>
                  </td>
                  <td>
                    <div class="row-wrap">
                      <span
                        class="badge"
                        :class="m.integration_status === 'connected' ? 'badge-success' : 'badge-neutral'"
                      >
                        {{ integrationLabel(m.integration_status) }}
                      </span>
                      <span
                        class="badge"
                        :class="m.monitoring_enabled ? 'badge-info' : 'badge-neutral'"
                      >
                        {{ m.monitoring_enabled ? '已启用监控' : '已停用监控' }}
                      </span>
                      <span
                        v-if="m.offer_complete"
                        class="badge badge-success"
                      >
                        <CheckCircle2 :size="12" />
                        交付方案完整
                      </span>
                      <span v-else class="badge badge-warning">
                        交付方案待补
                      </span>
                    </div>
                  </td>
                  <td>
                    <div class="row-wrap">
                      <button type="button" class="btn btn-sm" @click="editModel(m)">编辑</button>
                      <button
                        type="button"
                        class="btn btn-ghost btn-sm"
                        @click="selectEvidenceModel(m.id)"
                      >
                        <Eye :size="13" />
                        样本
                      </button>
                      <button
                        type="button"
                        class="btn btn-danger btn-sm"
                        aria-label="删除模型"
                        @click="removeModel(m)"
                      >
                        <Trash2 :size="13" />
                      </button>
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <form class="panel panel-body stack-md" @submit.prevent="saveModel">
          <div class="row-wrap" style="justify-content: space-between">
            <h2 class="panel-title">{{ editingModelId ? '编辑监控模型' : '新增监控模型' }}</h2>
            <button v-if="editingModelId" type="button" class="btn btn-ghost btn-sm" @click="resetModelForm">
              取消编辑
            </button>
          </div>

          <div class="two-col">
            <div>
              <label class="field-label">模型名称 *</label>
              <input v-model="modelForm.name" class="input" required placeholder="例如：Claude Code" />
            </div>
            <div>
              <label class="field-label">模型分类</label>
              <select v-model="modelForm.category" class="select">
                <option value="llm">大模型 (llm)</option>
                <option value="video_generation">视频生成 (video_generation)</option>
                <option v-if="modelForm.category === 'other'" value="other" disabled>其他（历史分类）</option>
              </select>
            </div>
          </div>

          <div class="two-col">
            <div>
              <label class="field-label">接入状态</label>
              <select v-model="modelForm.integration_status" class="select">
                <option value="not_connected">未接入（仅监控观察）</option>
                <option value="connected">已接入（可准备试卖）</option>
              </select>
            </div>
            <div style="display: flex; align-items: flex-end; padding-bottom: 6px">
              <label class="check-row">
                <input v-model="modelForm.monitoring_enabled" type="checkbox" />
                <span><strong>启用监控</strong>（至少填 1 个搜索词）</span>
              </label>
            </div>
          </div>

          <div>
            <label class="field-label">模型别名（逗号或换行分隔，用于识别标题归类）</label>
            <input
              v-model="modelForm.aliasesText"
              class="input"
              placeholder="例如：Claude, Claude API, Anthropic Claude"
            />
            <div class="muted-text" style="margin-top: 4px">
              仅标题命中模型名或别名时才归入证据；重叠命中取更长词，可同时命中多个独立名称。
            </div>
          </div>

          <div>
            <label class="field-label">监控搜索词（逗号或换行分隔，仅用于扩大采样范围）</label>
            <input
              v-model="modelForm.keywordsText"
              class="input"
              placeholder="例如：推理 API, Claude中转, Claude接口"
            />
            <div class="muted-text" style="margin-top: 4px">
              不同模型可共用搜索词；仅标题命中搜索词不会自动归入本模型证据。
            </div>
          </div>

          <div class="panel-subtle panel-body stack-sm">
            <button
              type="button"
              class="collapse-toggle"
              :aria-expanded="offerSectionOpen"
              @click="offerSectionOpen = !offerSectionOpen"
            >
              <span class="row-wrap" style="gap: 6px">
                <ChevronDown v-if="offerSectionOpen" :size="15" />
                <ChevronRight v-else :size="15" />
                <strong style="font-size: 13px">交付方案与发布条件确认（v1 草稿前置条件）</strong>
              </span>
              <span v-if="offerLoading" class="muted-text">读取中...</span>
              <span
                v-else-if="editingModel || offerSectionOpen"
                class="badge"
                :class="missingOfferLabels.length === 0 ? 'badge-success' : 'badge-warning'"
              >
                {{
                  missingOfferLabels.length === 0
                    ? `已就绪${currentOfferMeta?.offer_revision_id ? ` · ${currentOfferMeta.offer_revision_id.slice(0, 8)}` : ''}`
                    : `待补 ${missingOfferLabels.length} 项`
                }}
              </span>
              <span v-else class="muted-text">展开填写（可选）</span>
            </button>

            <div v-show="offerSectionOpen" class="stack-sm">
              <div>
                <label class="field-label">支持功能（逗号或换行分隔）</label>
                <input
                  v-model="modelForm.capabilitiesText"
                  class="input"
                  placeholder="例如：Claude Code 接入, Cursor 接入, OpenAI 兼容协议"
                />
              </div>
              <div class="two-col">
                <div>
                  <label class="field-label">售价（人民币元，自动存为分）</label>
                  <input
                    v-model="modelForm.priceYuanText"
                    type="number"
                    min="0"
                    step="0.01"
                    class="input"
                    placeholder="如：9.90"
                  />
                </div>
                <div>
                  <label class="field-label">计费单位</label>
                  <input v-model="modelForm.billing_unit" class="input" placeholder="如：按百万 Token / 按条数" />
                </div>
              </div>
              <div class="two-col">
                <div>
                  <label class="field-label">使用限制</label>
                  <input v-model="modelForm.usage_limits" class="input" placeholder="如：并发 5 QPS，禁止压测" />
                </div>
                <div>
                  <label class="field-label">交付方式</label>
                  <input v-model="modelForm.delivery_method" class="input" placeholder="如：10分钟内发 API Key + 教程" />
                </div>
              </div>
              <div>
                <label class="field-label">售后约定</label>
                <input v-model="modelForm.after_sales" class="input" placeholder="如：首日包调通，未用额度可按比例退" />
              </div>
              <label class="check-row">
                <input v-model="modelForm.publication_requirements_confirmed" type="checkbox" />
                <span>已确认具备闲鱼对应类目发布与上游转售条件</span>
              </label>
            </div>
          </div>

          <button type="submit" class="btn btn-primary">
            <Save :size="14" />
            {{ editingModelId ? '保存模型修改' : '创建监控模型' }}
          </button>
        </form>
      </div>

      <div class="panel">
        <div class="panel-header">
          <div class="row-wrap">
            <h2 class="panel-title">固定批次证据抽检</h2>
            <span v-if="selectedEvidenceModel" class="badge badge-info">
              当前模型：{{ selectedEvidenceModel.name }}
            </span>
          </div>
          <div class="row-wrap">
            <div class="tab-bar" role="group" aria-label="证据抽检数据分区">
              <button
                type="button"
                class="tab-btn"
                :class="{ active: evidenceDataset === 'market' }"
                @click="switchEvidenceDataset('market')"
              >
                市场样本
              </button>
              <button
                type="button"
                class="tab-btn"
                :class="{ active: evidenceDataset === 'demo' }"
                @click="switchEvidenceDataset('demo')"
              >
                演示数据
              </button>
            </div>
            <select
              v-model="selectedEvidenceModelId"
              class="select"
              style="min-width: 190px; width: auto"
              aria-label="选择模型查看证据"
              @change="loadModelEvidence(false)"
            >
              <option v-if="!models.length" :value="null">暂无模型</option>
              <option v-for="m in models" :key="m.id" :value="m.id">
                {{ m.name }}（{{ integrationLabel(m.integration_status) }}）
              </option>
            </select>
            <select
              v-model="selectedEvidenceRunId"
              class="select"
              style="min-width: 260px; width: auto"
              aria-label="选择固定证据批次"
              @change="loadModelEvidence(false)"
            >
              <option value="">最新完整成功批次（默认）</option>
              <option v-for="r in evidenceRuns" :key="r.id" :value="r.id">
                #{{ r.id }} · {{ runStatusMeta(r.status).label }} · {{ r.source_name }}（{{ r.observation_count }}条）
              </option>
            </select>
            <button
              type="button"
              class="btn btn-sm"
              :disabled="!selectedEvidenceModelId || evidenceLoading"
              @click="loadModelEvidence(false)"
            >
              <RefreshCw :size="13" />
              刷新样本
            </button>
          </div>
        </div>

        <div v-if="selectedEvidenceModel" class="panel-body stack-sm" style="border-bottom: 1px solid var(--border)">
          <div class="row-wrap" style="font-size: 12.5px">
            <span>
              <strong>识别名称/别名：</strong>
              {{ [selectedEvidenceModel.name, ...selectedEvidenceModel.aliases].join(' / ') }}
            </span>
            <span class="muted-text">｜</span>
            <span>
              <strong>共享搜索词（不参与归类）：</strong>
              {{ selectedEvidenceModel.keywords.join(' / ') || '无' }}
            </span>
            <span v-if="selectedEvidenceRun" class="badge badge-neutral">
              批次 #{{ selectedEvidenceRun.id }} · {{ formatUtcDisplay(selectedEvidenceRun.observed_at) }}
            </span>
          </div>
          <div v-if="evidenceError" class="banner banner-danger">
            {{ evidenceError }}
          </div>
        </div>

        <div v-if="!selectedEvidenceModel" class="panel-body">
          <p class="muted-text" style="margin: 0">请先创建并保存一个模型，系统将自动展示该模型在固定批次中的归类样本。</p>
        </div>
        <div v-else-if="evidenceLoading && !evidenceItems.length" class="panel-body">
          <p class="muted-text" style="margin: 0">正在读取固定批次证据样本...</p>
        </div>
        <div v-else-if="!evidenceItems.length" class="panel-body">
          <p v-if="!hasSucceededEvidenceRun && !selectedEvidenceRunId" class="muted-text" style="margin: 0">
            当前数据分区尚未产生完整成功的采集或导入批次；可先导入覆盖完整监控词的样本，或在上方下拉框手动选择部分样本批次查看证据。
          </p>
          <p v-else class="muted-text" style="margin: 0">
            当前选定批次下，没有商品标题命中「{{ selectedEvidenceModel.name }}」的名称或别名（仅命中搜索词的商品不会串入该模型）。
          </p>
        </div>
        <div v-else class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>商品 ID 与标题</th>
                <th>卖家</th>
                <th class="num-col">标价</th>
                <th class="num-col">想要人数</th>
                <th class="num-col">浏览量</th>
                <th>来源与观察时间</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="obs in evidenceItems" :key="obs.id">
                <td>
                  <a :href="obs.listing_url" target="_blank" rel="noopener noreferrer" style="font-weight: 550">
                    {{ obs.title }}
                  </a>
                  <div class="muted-text mono" style="margin-top: 2px">{{ obs.item_id }}</div>
                </td>
                <td>
                  <span v-if="obs.seller_id" class="mono">{{ obs.seller_id }}</span>
                  <MetricValue v-else :value="null" missing-label="卖家缺失" />
                </td>
                <td class="num-col"><MetricValue :value="fenToYuan(obs.price_fen)" kind="price" /></td>
                <td class="num-col"><MetricValue :value="obs.want_count" /></td>
                <td class="num-col"><MetricValue :value="obs.view_count" /></td>
                <td>
                  <div class="row-wrap">
                    <span class="badge badge-neutral">{{ obs.source_name }}</span>
                    <span class="mono">{{ formatUtcDisplay(obs.observed_at) }}</span>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
          <div v-if="evidenceNextCursor" class="panel-body" style="border-top: 1px solid var(--border)">
            <button
              type="button"
              class="btn btn-sm"
              :disabled="evidenceLoading"
              @click="loadModelEvidence(true)"
            >
              加载更多固定证据
            </button>
          </div>
        </div>
      </div>
    </section>

    <!-- TAB 2: Schedule & Import -->
    <section v-if="activeTab === 'collection'" class="stack-md">
      <div class="two-col-wide">
        <form class="panel panel-body stack-md" @submit.prevent="saveSchedule">
          <div class="row-wrap" style="justify-content: space-between">
            <h2 class="panel-title">
              <CalendarClock :size="15" style="vertical-align: -2px; margin-right: 6px" />
              每日定时采集设置
            </h2>
            <span v-if="scheduleMeta?.next_run_at" class="badge badge-info">
              下次计划：{{ formatUtcDisplay(scheduleMeta.next_run_at) }}
            </span>
          </div>

          <label class="check-row">
            <input v-model="schedule.enabled" type="checkbox" />
            <span>启用本地每日定时采集（运行期间按设定时区触发）</span>
          </label>

          <div class="two-col">
            <div>
              <label class="field-label">采集来源</label>
              <select v-model="schedule.source_id" class="select">
                <option
                  v-for="src in captureSources"
                  :key="src.id"
                  :value="src.id"
                  :disabled="!src.available"
                >
                  {{ src.name }}（{{ datasetLabel(src.dataset) }}）{{ src.available ? '' : ` - ${src.unavailable_reason || '不可用'}` }}
                </option>
              </select>
            </div>
            <div>
              <label class="field-label">每日执行时间 (HH:mm)</label>
              <input v-model="schedule.local_time" type="time" class="input" required />
            </div>
          </div>

          <div>
            <label class="field-label">IANA 时区</label>
            <select v-model="schedule.timezone" class="select">
              <option v-for="tz in timezoneOptions" :key="tz" :value="tz">
                {{ tz === 'Asia/Shanghai' ? 'Asia/Shanghai (北京时间)' : tz }}
              </option>
            </select>
          </div>

          <div v-if="scheduleMeta" class="row-wrap muted-text" style="gap: 14px">
            <span>最近完整成功：{{ formatUtcDisplay(scheduleMeta.latest_success_at) }}</span>
            <span>最近失败/不全：{{ formatUtcDisplay(scheduleMeta.latest_failure_at) }}</span>
          </div>

          <div class="row-wrap">
            <button type="submit" class="btn btn-primary">
              <Save :size="14" />
              保存调度配置
            </button>
            <button
              v-for="src in captureSources"
              :key="src.id"
              type="button"
              class="btn"
              :disabled="busyCollection || !src.available"
              :title="src.available ? `触发 ${src.name}` : src.unavailable_reason || '不可用'"
              @click="triggerCapture(src)"
            >
              <RefreshCw :size="14" />
              手动采集：{{ src.name }}
              <span v-if="!src.available" class="badge badge-danger">不可用</span>
            </button>
          </div>

          <div v-if="captureJob" class="panel-subtle panel-body stack-sm">
            <div class="row-wrap" style="justify-content: space-between">
              <div class="row-wrap">
                <strong style="font-size: 12.5px">采集任务</strong>
                <span class="mono">{{ captureJob.id.slice(0, 12) }}</span>
              </div>
              <span class="badge" :class="jobStatusMeta(captureJob.status).cls">
                {{ jobStatusMeta(captureJob.status).label }}
              </span>
            </div>
            <div v-if="captureJob.status === 'succeeded' && captureJob.result?.run_id" class="muted-text">
              已完成入库，生成采集批次 <span class="mono">#{{ captureJob.result.run_id }}</span>。
            </div>
            <div v-if="captureJob.status === 'failed' && captureJob.error" style="color: var(--status-danger); font-size: 12.5px">
              {{ captureJob.error.message }}
              <span v-if="captureJob.error.fields && Object.keys(captureJob.error.fields).length">
                （{{ Object.entries(captureJob.error.fields).map(([k, v]) => `${k}: ${String(v)}`).join('；') }}）
              </span>
            </div>
          </div>
        </form>

        <div class="panel panel-body stack-md">
          <h2 class="panel-title">
            <Upload :size="15" style="vertical-align: -2px; margin-right: 6px" />
            CSV / JSON 样本导入（异步任务队列）
          </h2>
          <p class="muted-text" style="margin: 0">
            支持 UTF-8 CSV 与 JSON 数组。缺失值（空 / null）严格存为空，真实 <code>0</code> 照常保存；同一批重复导入不会增加历史。
          </p>
          <div>
            <label class="field-label">选择文件（.csv 或 .json）</label>
            <input ref="fileInputRef" type="file" accept=".csv,.json" class="input" @change="handleFilePick" />
          </div>
          <div class="two-col">
            <div>
              <label class="field-label">数据分区</label>
              <select v-model="importDataset" class="select">
                <option value="market">市场样本（market）</option>
                <option value="demo">演示数据（demo）</option>
              </select>
            </div>
            <div>
              <label class="field-label">数据来源标识 *</label>
              <input v-model="importSourceLabel" class="input" placeholder="csv_import / manual_export" />
            </div>
          </div>
          <div class="two-col">
            <div>
              <label class="field-label">观察时间（本地时间，提交转为 UTC）*</label>
              <input v-model="importObservedAt" type="datetime-local" class="input" />
            </div>
            <div>
              <label class="field-label">覆盖搜索词（可选，逗号分隔）</label>
              <input v-model="importCoveredKeywords" class="input" placeholder="例如：Claude Code, Seedance" />
            </div>
          </div>
          <label class="check-row">
            <input v-model="importCoverageComplete" type="checkbox" />
            <span>已包含全部启用监控词（完整覆盖可用于更新榜单）</span>
          </label>
          <button
            type="button"
            class="btn btn-primary"
            :disabled="busyCollection || !selectedFile"
            @click="handleImportUpload"
          >
            <Upload :size="14" />
            {{ busyCollection ? '导入处理中...' : '提交导入任务' }}
          </button>

          <div v-if="importJob" class="panel-subtle panel-body stack-sm">
            <div class="row-wrap" style="justify-content: space-between">
              <div class="row-wrap">
                <strong style="font-size: 12.5px">导入任务</strong>
                <span class="mono">{{ importJob.id.slice(0, 12) }}</span>
              </div>
              <span class="badge" :class="jobStatusMeta(importJob.status).cls">
                {{ jobStatusMeta(importJob.status).label }}
              </span>
            </div>
            <div v-if="importJob.status === 'succeeded' && importJob.result?.run_id" class="muted-text">
              已完成入库，生成采集批次 <span class="mono">#{{ importJob.result.run_id }}</span>。
            </div>
            <div v-if="importJob.status === 'failed' && importJob.error" style="color: var(--status-danger); font-size: 12.5px">
              {{ importJob.error.message }}
              <span v-if="importJob.error.fields && Object.keys(importJob.error.fields).length">
                （{{ Object.entries(importJob.error.fields).map(([k, v]) => `${k}: ${String(v)}`).join('；') }}）
              </span>
            </div>
          </div>
        </div>
      </div>

      <div class="panel">
        <div class="panel-header">
          <h2 class="panel-title">采集与导入运行记录（{{ runs.length }}）</h2>
          <div class="tab-bar" role="group" aria-label="运行记录数据分区">
            <button
              type="button"
              class="tab-btn"
              :class="{ active: activeDataset === 'market' }"
              @click="switchDataset('market')"
            >
              市场样本
            </button>
            <button
              type="button"
              class="tab-btn"
              :class="{ active: activeDataset === 'demo' }"
              @click="switchDataset('demo')"
            >
              演示数据
            </button>
          </div>
        </div>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>批次</th>
                <th>状态</th>
                <th>来源与覆盖范围</th>
                <th class="num-col">观察数</th>
                <th>观察时间</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in runs" :key="r.id">
                <td class="mono">#{{ r.id }}</td>
                <td>
                  <span class="badge" :class="runStatusMeta(r.status).cls">
                    {{ runStatusMeta(r.status).label }}
                  </span>
                </td>
                <td>
                  <div class="row-wrap">
                    <span class="badge badge-neutral">{{ r.source_name }}</span>
                    <span v-if="r.dataset === 'demo'" class="badge badge-demo">演示</span>
                    <span class="badge" :class="r.coverage_complete ? 'badge-success' : 'badge-warning'">
                      {{ r.coverage_complete ? '完整覆盖' : '部分样本' }}
                    </span>
                  </div>
                  <div v-if="r.covered_keywords.length" class="muted-text" style="margin-top: 4px">
                    词：{{ r.covered_keywords.join(' / ') }}
                  </div>
                  <div
                    v-if="r.failed_keywords?.length"
                    class="muted-text"
                    style="margin-top: 2px; color: var(--status-danger)"
                  >
                    失败词：{{ r.failed_keywords.join(' / ') }}
                  </div>
                </td>
                <td class="num-col">{{ r.observation_count }}</td>
                <td class="mono">{{ formatUtcDisplay(r.observed_at) }}</td>
                <td>
                  <button
                    type="button"
                    class="btn btn-sm"
                    :disabled="r.observation_count === 0"
                    @click="inspectRun(r)"
                  >
                    查看样本
                  </button>
                </td>
              </tr>
              <tr v-if="!runs.length">
                <td colspan="6" class="muted-text" style="text-align: center; padding: 20px">
                  当前分区暂无运行记录
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>

    <!-- TAB 3: Product Sample Explorer -->
    <section v-if="activeTab === 'products'" class="stack-md">
      <div class="panel panel-body stack-sm">
        <div class="row-wrap" style="justify-content: space-between">
          <div class="row-wrap">
            <div class="tab-bar" role="group" aria-label="样本库数据分区">
              <button
                type="button"
                class="tab-btn"
                :class="{ active: activeDataset === 'market' }"
                @click="switchDataset('market')"
              >
                市场样本 (market)
              </button>
              <button
                type="button"
                class="tab-btn"
                :class="{ active: activeDataset === 'demo' }"
                @click="switchDataset('demo')"
              >
                演示数据 (demo)
              </button>
            </div>
            <select
              v-model="selectedRunId"
              class="select"
              style="min-width: 280px; width: auto"
              aria-label="选择采集批次"
              @change="handleSelectRun"
            >
              <option v-if="!runs.length" :value="null">当前分区暂无批次</option>
              <option v-for="r in runs" :key="r.id" :value="r.id">
                #{{ r.id }} · {{ r.source_name }} · {{ formatUtcDisplay(r.observed_at) }}（{{ r.observation_count }}条）
              </option>
            </select>
          </div>
          <span v-if="itemLookupMode" class="badge badge-info">
            正在按商品 ID「{{ productQuery.trim() }}」查看跨批次历史
          </span>
        </div>

        <div class="row-wrap" style="justify-content: space-between">
          <div class="row-wrap" style="flex: 1">
            <input
              v-model="productQuery"
              type="search"
              class="input"
              style="max-width: 320px"
              placeholder="输入关键词筛当前批次，或按商品 ID 查跨批次历史..."
              @keydown.enter="handleQueryObservations(false)"
            />
            <label class="check-row">
              <input v-model="missingOnly" type="checkbox" />
              <span>仅显示存在缺失字段的样本</span>
            </label>
          </div>
          <div class="row-wrap">
            <button type="button" class="btn" @click="handleQueryObservations(false)">查看批次样本</button>
            <button
              type="button"
              class="btn btn-ghost"
              :disabled="!productQuery.trim()"
              @click="handleQueryObservations(true)"
            >
              <History :size="13" />
              按商品 ID 查跨批次历史
            </button>
          </div>
        </div>
      </div>

      <div class="panel table-wrap">
        <table class="data-table">
          <thead>
            <tr>
              <th>商品 ID 与标题</th>
              <th>卖家</th>
              <th class="num-col">标价</th>
              <th class="num-col">想要人数</th>
              <th class="num-col">浏览量</th>
              <th>观察时间</th>
              <th>来源 / 详情历史</th>
            </tr>
          </thead>
          <tbody>
            <template v-for="obs in filteredObservations" :key="obs.id">
              <tr>
                <td>
                  <a :href="obs.listing_url" target="_blank" rel="noopener noreferrer" style="font-weight: 550">
                    {{ obs.title }}
                  </a>
                  <div class="row-wrap" style="margin-top: 4px">
                    <span class="mono">{{ obs.item_id }}</span>
                    <a
                      :href="obs.listing_url"
                      target="_blank"
                      rel="noopener noreferrer"
                      class="muted-text"
                      style="display: inline-flex; align-items: center; gap: 3px"
                    >
                      <ExternalLink :size="11" />
                      原链接
                    </a>
                  </div>
                </td>
                <td>
                  <span v-if="obs.seller_id" class="mono">{{ obs.seller_id }}</span>
                  <MetricValue v-else :value="null" missing-label="卖家缺失" />
                </td>
                <td class="num-col"><MetricValue :value="fenToYuan(obs.price_fen)" kind="price" /></td>
                <td class="num-col"><MetricValue :value="obs.want_count" /></td>
                <td class="num-col"><MetricValue :value="obs.view_count" /></td>
                <td class="mono">{{ formatUtcDisplay(obs.observed_at) }}</td>
                <td>
                  <div class="row-wrap">
                    <span class="badge badge-neutral">{{ obs.source_name }}</span>
                    <span v-if="obs.dataset === 'demo'" class="badge badge-demo">演示</span>
                    <button
                      type="button"
                      class="btn btn-ghost btn-sm"
                      @click="toggleSampleHistory(obs)"
                    >
                      <History :size="13" />
                      详情与历史
                    </button>
                  </div>
                </td>
              </tr>
              <tr v-if="expandedObsId === obs.id">
                <td colspan="7" style="background: var(--surface); padding: 12px 16px">
                  <div class="stack-sm">
                    <div class="row-wrap" style="gap: 16px; font-size: 12.5px">
                      <span>
                        <strong>原链接：</strong>
                        <a :href="obs.listing_url" target="_blank" rel="noopener noreferrer" class="mono">
                          {{ obs.listing_url }}
                        </a>
                      </span>
                      <span>
                        <strong>描述：</strong>
                        <span v-if="obs.description">{{ obs.description }}</span>
                        <MetricValue v-else :value="null" missing-label="无描述" />
                      </span>
                      <span>
                        <strong>封面：</strong>
                        <a v-if="obs.cover_url" :href="obs.cover_url" target="_blank" rel="noopener noreferrer">
                          查看封面
                        </a>
                        <MetricValue v-else :value="null" missing-label="无封面" />
                      </span>
                    </div>
                    <strong style="font-size: 12px">商品 {{ obs.item_id }} 跨批次历史（{{ (observationHistories[obs.item_id] || []).length }} 条）：</strong>
                    <div
                      v-for="snap in observationHistories[obs.item_id] || []"
                      :key="snap.id"
                      class="row-wrap"
                      style="gap: 14px; font-size: 12.5px"
                    >
                      <span class="mono">{{ formatUtcDisplay(snap.observed_at) }}</span>
                      <span class="mono">批次 #{{ snap.run_id }}</span>
                      <span>标价：<MetricValue :value="fenToYuan(snap.price_fen)" kind="price" /></span>
                      <span>想要：<MetricValue :value="snap.want_count" /></span>
                      <span>浏览：<MetricValue :value="snap.view_count" /></span>
                      <span class="badge badge-neutral">{{ snap.source_name }}</span>
                      <a :href="snap.listing_url" target="_blank" rel="noopener noreferrer">原链接</a>
                    </div>
                  </div>
                </td>
              </tr>
            </template>
            <tr v-if="!filteredObservations.length">
              <td colspan="7" class="muted-text" style="text-align: center; padding: 20px">
                暂无商品样本，请先在「采集调度与导入」导入文件，或切换数据分区/批次。
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.tab-bar {
  display: inline-flex;
  padding: 3px;
  border-radius: var(--radius-md);
  background: var(--surface-subtle);
  border: 1px solid var(--border);
  gap: 2px;
}

.tab-btn {
  padding: 6px 12px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--ink-secondary);
  font-size: 13px;
  font-weight: 550;
}

.tab-btn.active {
  background: var(--bg);
  color: var(--ink);
  border: 1px solid var(--border);
}

.models-grid {
  display: grid;
  grid-template-columns: minmax(340px, 1.05fr) minmax(360px, 1fr);
  gap: var(--space-4);
  align-items: start;
}

.two-col {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-3);
}

.two-col-wide {
  display: grid;
  grid-template-columns: 1.2fr 1fr;
  gap: var(--space-4);
  align-items: start;
}

.check-row {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  cursor: pointer;
}

.collapse-toggle {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 0;
  border: none;
  background: transparent;
  color: var(--ink);
  cursor: pointer;
  text-align: left;
}

.muted-text {
  font-size: 12.5px;
  color: var(--muted);
}

.row-selected td {
  background: var(--surface-subtle);
}

@media (max-width: 1024px) {
  .models-grid,
  .two-col-wide {
    grid-template-columns: 1fr;
  }
}
</style>

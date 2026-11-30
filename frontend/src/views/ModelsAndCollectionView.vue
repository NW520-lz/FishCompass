<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  ExternalLink,
  History,
  Plus,
  RefreshCw,
  Save,
  Trash2,
  Upload,
} from 'lucide-vue-next';
import { ApiError, api } from '@/api/client';
import { useToast } from '@/composables/useToast';
import type {
  CaptureRunV1,
  CollectionSettings,
  Dataset,
  ModelPayload,
  MonitoredModel,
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
}

// --- Models State ---
const models = ref<MonitoredModel[]>([]);
const editingModelId = ref<number | null>(null);
const modelForm = reactive({
  name: '',
  category: 'llm' as 'llm' | 'video' | 'other',
  aliasesText: '',
  keywordsText: '',
  is_integrated: false,
  supported_features: '',
  billing_unit: '',
  price_tiers: '',
  usage_limits: '',
  delivery_method: '',
  after_sales_policy: '',
  category_permission_confirmed: false,
  resale_eligibility_confirmed: false,
  notes: '',
});

function splitCommaTerms(raw: string): string[] {
  return raw
    .split(/[,，\n]/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function resetModelForm() {
  editingModelId.value = null;
  modelForm.name = '';
  modelForm.category = 'llm';
  modelForm.aliasesText = '';
  modelForm.keywordsText = '';
  modelForm.is_integrated = false;
  modelForm.supported_features = '';
  modelForm.billing_unit = '';
  modelForm.price_tiers = '';
  modelForm.usage_limits = '';
  modelForm.delivery_method = '';
  modelForm.after_sales_policy = '';
  modelForm.category_permission_confirmed = false;
  modelForm.resale_eligibility_confirmed = false;
  modelForm.notes = '';
}

function editModel(m: MonitoredModel) {
  editingModelId.value = m.id;
  modelForm.name = m.name;
  modelForm.category = m.category;
  modelForm.aliasesText = m.aliases.join(', ');
  modelForm.keywordsText = m.keywords.join(', ');
  modelForm.is_integrated = m.is_integrated;
  modelForm.supported_features = m.supported_features;
  modelForm.billing_unit = m.billing_unit;
  modelForm.price_tiers = m.price_tiers;
  modelForm.usage_limits = m.usage_limits;
  modelForm.delivery_method = m.delivery_method;
  modelForm.after_sales_policy = m.after_sales_policy;
  modelForm.category_permission_confirmed = m.category_permission_confirmed;
  modelForm.resale_eligibility_confirmed = m.resale_eligibility_confirmed;
  modelForm.notes = m.notes;
}

async function saveModel() {
  const payload: ModelPayload = {
    name: modelForm.name.trim(),
    category: modelForm.category,
    aliases: splitCommaTerms(modelForm.aliasesText),
    keywords: splitCommaTerms(modelForm.keywordsText),
    is_integrated: modelForm.is_integrated,
    supported_features: modelForm.supported_features,
    billing_unit: modelForm.billing_unit,
    price_tiers: modelForm.price_tiers,
    usage_limits: modelForm.usage_limits,
    delivery_method: modelForm.delivery_method,
    after_sales_policy: modelForm.after_sales_policy,
    category_permission_confirmed: modelForm.category_permission_confirmed,
    resale_eligibility_confirmed: modelForm.resale_eligibility_confirmed,
    notes: modelForm.notes,
  };
  try {
    if (editingModelId.value) {
      await api.updateModel(editingModelId.value, payload);
      push('模型配置已更新', 'success');
    } else {
      await api.createModel(payload);
      push('已新增监控模型', 'success');
    }
    resetModelForm();
    models.value = await api.getModels();
  } catch (err) {
    push(err instanceof Error ? err.message : '保存模型失败', 'error');
  }
}

async function removeModel(m: MonitoredModel) {
  if (!window.confirm(`确定删除监控模型「${m.name}」吗？关联草稿也会被删除。`)) return;
  try {
    await api.deleteModel(m.id);
    push(`已删除模型 ${m.name}`, 'info');
    if (editingModelId.value === m.id) resetModelForm();
    models.value = await api.getModels();
  } catch (err) {
    push(err instanceof Error ? err.message : '删除失败', 'error');
  }
}

// --- Collection & Import State ---
function toLocalDateTimeInput(date = new Date()): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function formatUtcDisplay(iso: string | null): string {
  if (!iso) return '—';
  return `${iso.slice(0, 19).replace('T', ' ')} UTC`;
}

function fenToYuan(fen: number | null): number | null {
  return fen === null ? null : fen / 100;
}

function runStatusMeta(status: CaptureRunV1['status']): { label: string; cls: string } {
  switch (status) {
    case 'succeeded':
      return { label: '完整成功', cls: 'badge-success' };
    case 'partial':
      return { label: '部分样本', cls: 'badge-warning' };
    case 'running':
      return { label: '运行中', cls: 'badge-info' };
    case 'interrupted':
      return { label: '已中断', cls: 'badge-neutral' };
    default:
      return { label: '失败', cls: 'badge-danger' };
  }
}

function jobStatusMeta(status: V1Job['status']): { label: string; cls: string } {
  switch (status) {
    case 'succeeded':
      return { label: '已完成', cls: 'badge-success' };
    case 'failed':
      return { label: '失败', cls: 'badge-danger' };
    case 'running':
      return { label: '处理中', cls: 'badge-info' };
    default:
      return { label: '排队中', cls: 'badge-neutral' };
  }
}

const schedule = reactive({
  enabled: false,
  daily_time: '09:00',
  timezone: 'Asia/Shanghai',
  adapter_type: 'offline_fixture',
  active_fixture: 'offline_day1.json',
  stale_hours: 26,
});
const scheduleMeta = ref<CollectionSettings | null>(null);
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

async function loadCollectionTab() {
  const [settingsRes, runsRes] = await Promise.all([
    api.getCollectionSettings(),
    api.getCaptureRunsV1(activeDataset.value),
  ]);
  scheduleMeta.value = settingsRes;
  schedule.enabled = settingsRes.enabled;
  schedule.daily_time = settingsRes.daily_time;
  schedule.timezone = settingsRes.timezone;
  schedule.adapter_type = settingsRes.adapter_type;
  schedule.active_fixture = settingsRes.active_fixture;
  schedule.stale_hours = settingsRes.stale_hours;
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
    scheduleMeta.value = await api.updateCollectionSettings({ ...schedule });
    push('采集调度设置已保存', 'success');
  } catch (err) {
    push(err instanceof Error ? err.message : '保存调度设置失败', 'error');
  }
}

async function triggerNow(fixtureName: string, simulateFailure = false) {
  busyCollection.value = true;
  try {
    const res = await api.triggerCollection({
      fixture_name: fixtureName,
      simulate_failure: simulateFailure,
    });
    push(res.message, res.ok ? 'success' : 'error');
    activeDataset.value = 'demo';
    selectedRunId.value = res.run ? String(res.run.id) : null;
    itemLookupMode.value = false;
    await Promise.all([loadCollectionTab(), loadProductsTab()]);
    emit('status-changed');
  } catch (err) {
    push(err instanceof Error ? err.message : '执行采集失败', 'error');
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

async function pollImportJob(jobId: string): Promise<V1Job<{ run_id?: string }>> {
  const deadline = Date.now() + 15000;
  while (Date.now() < deadline) {
    const job = await api.getJobV1<{ run_id?: string }>(jobId);
    importJob.value = job;
    if (job.status === 'succeeded' || job.status === 'failed') {
      return job;
    }
    await new Promise((resolve) => window.setTimeout(resolve, 80));
  }
  throw new Error('导入任务超时，请刷新后查看运行记录');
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
    const finished = await pollImportJob(job_id);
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
    await Promise.all([loadCollectionTab(), loadProductsTab()]);
    emit('status-changed');
  } catch (err) {
    if (err instanceof ApiError && err.fields && Object.keys(err.fields).length) {
      const detail = Object.entries(err.fields)
        .map(([k, v]) => `${k}: ${String(v)}`)
        .join('；');
      push(`${err.message}（${detail}）`, 'error');
    } else {
      push(err instanceof Error ? err.message : '导入失败', 'error');
    }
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

onMounted(async () => {
  models.value = await api.getModels();
  const marketRuns = await api.getCaptureRunsV1('market');
  if (!marketRuns.items.length) {
    const demoRuns = await api.getCaptureRunsV1('demo');
    if (demoRuns.items.length) {
      activeDataset.value = 'demo';
    }
  }
  await Promise.all([loadCollectionTab(), loadProductsTab()]);
});
</script>

<template>
  <div class="stack-md">
    <header class="page-header">
      <div>
        <h1 class="page-title">模型与采集设置</h1>
        <p class="page-subtitle">
          维护模型别名/搜索词、我方交付规格与合规确认；配置每日采集调度并导入、排查商品样本。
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

    <!-- TAB 1: Models & Readiness -->
    <section v-if="activeTab === 'models'" class="models-grid">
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
                <th>接入与草稿就绪</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="m in models" :key="m.id">
                <td>
                  <div class="row-wrap">
                    <strong>{{ m.name }}</strong>
                    <span class="badge badge-neutral">
                      {{ m.category === 'llm' ? '大模型' : m.category === 'video' ? '视频生成' : '其他' }}
                    </span>
                  </div>
                  <div class="muted-text" style="margin-top: 4px">
                    别名：{{ m.aliases.join(' / ') || '无' }} ｜ 词：{{ m.keywords.join(' / ') || '无' }}
                  </div>
                </td>
                <td>
                  <div class="row-wrap">
                    <span class="badge" :class="m.is_integrated ? 'badge-success' : 'badge-neutral'">
                      {{ m.is_integrated ? '已接入' : '未接入' }}
                    </span>
                    <span
                      v-if="m.readiness.ready"
                      class="badge badge-success"
                    >
                      <CheckCircle2 :size="12" />
                      可生成草稿
                    </span>
                    <span v-else class="badge badge-warning">
                      待补 {{ m.readiness.missing_items.length }} 项
                    </span>
                  </div>
                </td>
                <td>
                  <div class="row-wrap">
                    <button type="button" class="btn btn-sm" @click="editModel(m)">编辑</button>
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
          <h2 class="panel-title">{{ editingModelId ? '编辑模型与交付信息' : '新增监控模型' }}</h2>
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
            <label class="field-label">类别</label>
            <select v-model="modelForm.category" class="select">
              <option value="llm">大模型</option>
              <option value="video">视频生成</option>
              <option value="other">其他</option>
            </select>
          </div>
        </div>

        <div>
          <label class="field-label">模型别名（逗号分隔，用于同模型归类）</label>
          <input
            v-model="modelForm.aliasesText"
            class="input"
            placeholder="例如：Claude, Claude API, Anthropic Claude"
          />
        </div>

        <div>
          <label class="field-label">监控搜索词（逗号分隔）</label>
          <input
            v-model="modelForm.keywordsText"
            class="input"
            placeholder="例如：Claude Code, Claude中转, Claude接口"
          />
        </div>

        <label class="check-row">
          <input v-model="modelForm.is_integrated" type="checkbox" />
          <span><strong>我方已接入该模型</strong>（未接入也可监控排名，但不可生成试卖草稿）</span>
        </label>

        <div class="panel-subtle panel-body stack-sm">
          <strong style="font-size: 13px">我方已确认交付规格与合规条件（生成草稿前置要求）</strong>
          <div>
            <label class="field-label">支持功能</label>
            <input
              v-model="modelForm.supported_features"
              class="input"
              placeholder="支持客户端、协议或分辨率范围"
            />
          </div>
          <div class="two-col">
            <div>
              <label class="field-label">计费单位</label>
              <input v-model="modelForm.billing_unit" class="input" placeholder="如：按百万 Token / 按条数" />
            </div>
            <div>
              <label class="field-label">售价档位</label>
              <input v-model="modelForm.price_tiers" class="input" placeholder="如：体验 ¥9.9；主力 ¥39" />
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
            <label class="field-label">售后规则</label>
            <input v-model="modelForm.after_sales_policy" class="input" placeholder="如：首日包调通，未用额度可按比例退" />
          </div>
          <label class="check-row">
            <input v-model="modelForm.category_permission_confirmed" type="checkbox" />
            <span>已核实闲鱼对应类目发布权限</span>
          </label>
          <label class="check-row">
            <input v-model="modelForm.resale_eligibility_confirmed" type="checkbox" />
            <span>已核实上游接口/服务转售与销售资格</span>
          </label>
        </div>

        <div>
          <label class="field-label">备注</label>
          <input v-model="modelForm.notes" class="input" placeholder="运营备注" />
        </div>

        <button type="submit" class="btn btn-primary">
          <Save :size="14" />
          {{ editingModelId ? '保存模型修改' : '创建监控模型' }}
        </button>
      </form>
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
            <span v-if="scheduleMeta?.next_scheduled_at" class="badge badge-info">
              下次计划：{{ scheduleMeta.next_scheduled_at.slice(0, 16).replace('T', ' ') }}
            </span>
          </div>

          <label class="check-row">
            <input v-model="schedule.enabled" type="checkbox" />
            <span>启用本地每日定时采集（离线演示适配器）</span>
          </label>

          <div class="two-col">
            <div>
              <label class="field-label">每日执行时间 (HH:MM)</label>
              <input v-model="schedule.daily_time" type="time" class="input" />
            </div>
            <div>
              <label class="field-label">时区</label>
              <select v-model="schedule.timezone" class="select">
                <option value="Asia/Shanghai">Asia/Shanghai (北京时间)</option>
                <option value="UTC">UTC</option>
                <option value="America/Chicago">America/Chicago</option>
              </select>
            </div>
          </div>

          <div class="two-col">
            <div>
              <label class="field-label">默认离线样本集</label>
              <select v-model="schedule.active_fixture" class="select">
                <option value="offline_day1.json">offline_day1.json（第1天）</option>
                <option value="offline_day2.json">offline_day2.json（第2天增量）</option>
              </select>
            </div>
            <div>
              <label class="field-label">数据过期提醒阈值（小时）</label>
              <input v-model.number="schedule.stale_hours" type="number" min="1" max="168" class="input" />
            </div>
          </div>

          <div class="row-wrap">
            <button type="submit" class="btn btn-primary">
              <Save :size="14" />
              保存调度配置
            </button>
            <button
              type="button"
              class="btn"
              :disabled="busyCollection"
              @click="triggerNow('offline_day1.json')"
            >
              <RefreshCw :size="14" />
              手动触发 Day 1
            </button>
            <button
              type="button"
              class="btn"
              :disabled="busyCollection"
              @click="triggerNow('offline_day2.json')"
            >
              <RefreshCw :size="14" />
              手动触发 Day 2
            </button>
            <button
              type="button"
              class="btn btn-danger"
              :disabled="busyCollection"
              @click="triggerNow(schedule.active_fixture, true)"
            >
              <AlertTriangle :size="14" />
              模拟采集失败
            </button>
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

.muted-text {
  font-size: 12.5px;
  color: var(--muted);
}

@media (max-width: 1024px) {
  .models-grid,
  .two-col-wide {
    grid-template-columns: 1fr;
  }
}
</style>

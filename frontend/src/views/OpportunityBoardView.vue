<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';
import {
  AlertTriangle,
  Database,
  Eye,
  Info,
  RefreshCw,
  Search,
  Sparkles,
  Upload,
} from 'lucide-vue-next';
import { ApiError, api, pollJobV1 } from '@/api/client';
import { useToast } from '@/composables/useToast';
import {
  categoryLabel,
  datasetLabel,
  formatApiError,
  formatFenYuanText,
  formatUtcDisplay,
  jobStatusMeta,
  reasonCodeLabel,
  runStatusMeta,
} from '@/utils/format';
import type {
  CaptureRunV1,
  CaptureSourceV1,
  Dataset,
  ModelCreateV1,
  ModelOfferV1,
  ModelV1,
  OpportunityBoardV1,
  OpportunityEntryV1,
  V1Job,
} from '@/types/api';
import MetricValue from '@/components/MetricValue.vue';
import ModelEvidenceDrawer from '@/components/ModelEvidenceDrawer.vue';

const emit = defineEmits<{
  'status-changed': [];
}>();

const router = useRouter();
const { push } = useToast();

const loading = ref(true);
const actionBusy = ref(false);
const activeDataset = ref<Dataset>('market');
const board = ref<OpportunityBoardV1 | null>(null);
const models = ref<ModelV1[]>([]);
const captureSources = ref<CaptureSourceV1[]>([]);
const selectedSourceId = ref('');
const activeCaptureJob = ref<V1Job<{ run_id?: string }> | null>(null);

const categoryFilter = ref('');
const integratedFilter = ref('');
const searchQuery = ref('');

const activeDrawerModelId = ref<string | null>(null);
const pinnedDrawerRunId = ref<string | null>(null);
const pinnedDrawerRun = ref<CaptureRunV1 | null>(null);

const DEMO_SEED_MODELS: ModelCreateV1[] = [
  {
    name: 'Seedance 视频生成',
    category: 'video_generation',
    aliases: ['Seedance', '即梦 Seedance', 'Seedance 2.0'],
    keywords: ['Seedance', 'Seedance API', 'AI视频生成接口'],
    monitoring_enabled: true,
    integration_status: 'not_connected',
  },
  {
    name: 'Claude Code',
    category: 'llm',
    aliases: ['Claude', 'Claude API', 'Anthropic Claude'],
    keywords: ['Claude Code', 'Claude中转', 'Claude接口'],
    monitoring_enabled: true,
    integration_status: 'connected',
  },
  {
    name: 'Gemini 2.5 Pro',
    category: 'llm',
    aliases: ['Gemini', 'Gemini Pro', 'Google Gemini API'],
    keywords: ['Gemini API', 'Gemini 2.5', 'Gemini中转'],
    monitoring_enabled: true,
    integration_status: 'connected',
  },
  {
    name: 'DeepSeek R1',
    category: 'llm',
    aliases: ['DeepSeek', '满血R1', 'DeepSeek API'],
    keywords: ['DeepSeek R1', '满血R1', 'DeepSeek接口'],
    monitoring_enabled: true,
    integration_status: 'connected',
  },
  {
    name: 'Codex 编程额度',
    category: 'llm',
    aliases: ['Codex', 'OpenAI Codex'],
    keywords: ['Codex', 'Codex CLI', 'Codex额度'],
    monitoring_enabled: true,
    integration_status: 'not_connected',
  },
];

const modelsById = computed<Record<string, ModelV1>>(() =>
  Object.fromEntries(models.value.map((m) => [m.id, m]))
);

const selectedSource = computed(
  () => captureSources.value.find((s) => s.id === selectedSourceId.value) ?? null
);

const firstAvailableSource = computed(
  () => captureSources.value.find((s) => s.available) ?? null
);

const isCompletelyEmpty = computed(
  () => !loading.value && models.value.length === 0
);

const isDatasetEmpty = computed(
  () => !loading.value && models.value.length > 0 && board.value?.data_status === 'empty'
);

function matchesFilters(entry: OpportunityEntryV1): boolean {
  if (categoryFilter.value && entry.category !== categoryFilter.value) {
    return false;
  }
  if (integratedFilter.value && entry.integration_status !== integratedFilter.value) {
    return false;
  }
  const qLow = searchQuery.value.trim().toLowerCase();
  if (qLow) {
    const model = modelsById.value[entry.model_id];
    const terms = [entry.name, ...(model?.aliases ?? []), ...(model?.keywords ?? [])];
    if (!terms.some((term) => term.toLowerCase().includes(qLow))) {
      return false;
    }
  }
  return true;
}

const filteredRanked = computed(() => {
  if (!board.value) return [];
  return board.value.ranked
    .map((entry, idx) => ({ entry, rank: idx + 1 }))
    .filter(({ entry }) => matchesFilters(entry));
});

const filteredWatching = computed(() => {
  if (!board.value) return [];
  return board.value.watching.filter((entry) => matchesFilters(entry));
});

async function loadBoard(dataset = activeDataset.value) {
  loading.value = true;
  try {
    const [boardData, modelsRes, sourcesRes] = await Promise.all([
      api.getOpportunitiesV1(dataset),
      api.getModelsV1(),
      api.getCaptureSourcesV1(),
    ]);
    board.value = boardData;
    models.value = modelsRes.items;
    captureSources.value = sourcesRes.items;
    if (!selectedSourceId.value || !sourcesRes.items.some((s) => s.id === selectedSourceId.value)) {
      const preferred =
        sourcesRes.items.find((s) => s.id === 'offline-day2' && s.available) ??
        sourcesRes.items.find((s) => s.available) ??
        sourcesRes.items[0];
      selectedSourceId.value = preferred?.id ?? '';
    }
  } catch (err) {
    push(formatApiError(err, '加载机会榜失败'), 'error');
  } finally {
    loading.value = false;
  }
}

async function switchDataset(dataset: Dataset) {
  if (activeDataset.value === dataset) return;
  activeDataset.value = dataset;
  await loadBoard(dataset);
}

async function runCaptureAndRefresh(sourceId: string) {
  const { job_id } = await api.triggerCaptureRunV1({ source_id: sourceId });
  activeCaptureJob.value = { id: job_id, kind: 'capture', status: 'queued', result: null, error: null };
  const finished = await pollJobV1<{ run_id?: string }>(job_id, {
    onUpdate: (job) => {
      activeCaptureJob.value = job;
    },
  });

  if (finished.status === 'failed') {
    const msg = finished.error?.message || '执行采集失败';
    push(msg, 'error');
    await loadBoard(activeDataset.value);
    emit('status-changed');
    return;
  }

  const targetDataset = captureSources.value.find((s) => s.id === sourceId)?.dataset ?? 'demo';
  activeDataset.value = targetDataset;
  await loadBoard(targetDataset);
  emit('status-changed');
  const runId = finished.result?.run_id;
  push(runId ? `采集完成（批次 #${runId}）` : '采集完成', 'success');
}

async function handleTriggerSelectedCapture() {
  const source = selectedSource.value ?? firstAvailableSource.value;
  if (!source) {
    push('当前没有可用的采集来源', 'error');
    return;
  }
  if (!source.available) {
    push(source.unavailable_reason || '所选采集来源不可用', 'error');
    return;
  }
  actionBusy.value = true;
  try {
    await runCaptureAndRefresh(source.id);
  } catch (err) {
    push(formatApiError(err, '触发采集失败'), 'error');
  } finally {
    actionBusy.value = false;
  }
}

const DEMO_SEED_OFFERS: Record<string, ModelOfferV1> = {
  'Claude Code': {
    capabilities: ['支持 Claude Code', '支持 Cursor 与 Cline 接入', '兼容 Anthropic 与 OpenAI 协议'],
    price_fen: 990,
    billing_unit: '按百万 Token 计费',
    delivery_method: '拍下后 10 分钟内发专属 API Key 与接入说明',
    usage_limits: '单 Key 默认并发 5 QPS，禁止高频压测',
    after_sales: '首日包调通，未消耗额度 7 天内可按比例退还',
    publication_requirements_confirmed: true,
  },
  'Gemini 2.5 Pro': {
    capabilities: ['支持长上下文多模态理解', '支持 Cherry Studio 与 NextChat 接入'],
    price_fen: 1200,
    billing_unit: '按百万 Token 计费',
    delivery_method: '发独立 API Key 与国内直连中转地址',
    usage_limits: '单次请求上限 128K Token，禁止脚本刷量',
    after_sales: '提供客户端配置指导，7 天异常包换节点',
    publication_requirements_confirmed: true,
  },
};

async function handleInitDemoWorkspace() {
  actionBusy.value = true;
  try {
    for (const modelPayload of DEMO_SEED_MODELS) {
      try {
        await api.createModelV1(modelPayload);
      } catch (err) {
        if (err instanceof ApiError && err.status === 409) {
          continue;
        }
        throw err;
      }
    }
    const { items: currentModels } = await api.getModelsV1();
    for (const model of currentModels) {
      const demoOffer = DEMO_SEED_OFFERS[model.name];
      if (demoOffer && !model.offer_complete) {
        await api.saveModelOfferV1(model.id, demoOffer);
      }
    }
    await runCaptureAndRefresh('offline-day1');
  } catch (err) {
    push(formatApiError(err, '初始化演示数据失败'), 'error');
  } finally {
    actionBusy.value = false;
  }
}

function openDrawer(modelId: string) {
  pinnedDrawerRunId.value = board.value?.run?.id ?? null;
  pinnedDrawerRun.value = board.value?.run ?? null;
  activeDrawerModelId.value = modelId;
}

function closeDrawer() {
  activeDrawerModelId.value = null;
  pinnedDrawerRunId.value = null;
  pinnedDrawerRun.value = null;
}

onMounted(async () => {
  loading.value = true;
  try {
    const [marketBoard, modelsRes, sourcesRes] = await Promise.all([
      api.getOpportunitiesV1('market'),
      api.getModelsV1(),
      api.getCaptureSourcesV1(),
    ]);
    models.value = modelsRes.items;
    captureSources.value = sourcesRes.items;
    const preferred =
      sourcesRes.items.find((s) => s.id === 'offline-day2' && s.available) ??
      sourcesRes.items.find((s) => s.available) ??
      sourcesRes.items[0];
    selectedSourceId.value = preferred?.id ?? '';

    if (marketBoard.run === null && marketBoard.latest_attempt === null) {
      const demoBoard = await api.getOpportunitiesV1('demo');
      if (demoBoard.run !== null || demoBoard.latest_attempt !== null) {
        activeDataset.value = 'demo';
        board.value = demoBoard;
        return;
      }
    }
    board.value = marketBoard;
  } catch (err) {
    push(formatApiError(err, '加载机会榜失败'), 'error');
  } finally {
    loading.value = false;
  }
});
</script>

<template>
  <div class="stack-md">
    <header class="page-header">
      <div>
        <h1 class="page-title">机会榜</h1>
        <p class="page-subtitle">
          已接入与未接入模型同台排序：优先找<strong>已有需求且同行卖家较少</strong>的空档方向（以下指标均为当前固定批次统计）。
        </p>
      </div>
      <div class="row-wrap">
        <div class="tab-bar" role="group" aria-label="机会榜数据分区">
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

        <select
          v-model="selectedSourceId"
          class="select"
          style="width: auto; min-width: 190px"
          aria-label="选择采集来源"
          :disabled="actionBusy || !captureSources.length"
        >
          <option v-if="!captureSources.length" value="">暂无采集来源</option>
          <option
            v-for="src in captureSources"
            :key="src.id"
            :value="src.id"
            :disabled="!src.available"
          >
            {{ src.name }}（{{ datasetLabel(src.dataset) }}）{{ src.available ? '' : ` - ${src.unavailable_reason || '不可用'}` }}
          </option>
        </select>

        <button
          type="button"
          class="btn"
          :disabled="actionBusy || !selectedSource || !selectedSource.available"
          @click="handleTriggerSelectedCapture"
        >
          <RefreshCw :size="14" />
          {{ actionBusy ? '执行中...' : '执行采集' }}
        </button>

        <button
          type="button"
          class="btn btn-primary"
          :disabled="actionBusy"
          @click="router.push('/models?tab=collection')"
        >
          <Upload :size="14" />
          导入 / 采集设置
        </button>
      </div>
    </header>

    <!-- Active Capture Job Banner -->
    <div v-if="activeCaptureJob" class="banner banner-info">
      <div class="row-wrap">
        <strong style="font-size: 12.5px">采集任务</strong>
        <span class="mono">{{ activeCaptureJob.id.slice(0, 12) }}</span>
        <span class="badge" :class="jobStatusMeta(activeCaptureJob.status).cls">
          {{ jobStatusMeta(activeCaptureJob.status).label }}
        </span>
        <span v-if="activeCaptureJob.status === 'succeeded' && activeCaptureJob.result?.run_id" class="muted-inline">
          已生成批次 <span class="mono">#{{ activeCaptureJob.result.run_id }}</span>
        </span>
        <span v-else-if="activeCaptureJob.status === 'failed' && activeCaptureJob.error" style="color: var(--status-danger)">
          {{ activeCaptureJob.error.message }}
        </span>
      </div>
      <button type="button" class="btn btn-ghost btn-sm" @click="activeCaptureJob = null">收起</button>
    </div>

    <!-- Status & freshness banners -->
    <div
      v-if="
        board?.latest_attempt &&
        (board.latest_attempt.status === 'failed' || board.latest_attempt.status === 'interrupted')
      "
      class="banner banner-danger"
    >
      <div class="row-wrap">
        <AlertTriangle :size="16" />
        <span>
          <strong>最近一次采集{{ runStatusMeta(board.latest_attempt.status).label }}：</strong>
          批次 #{{ board.latest_attempt.id }} · {{ board.latest_attempt.source_name }}（{{
            formatUtcDisplay(board.latest_attempt.finished_at || board.latest_attempt.started_at)
          }}）
          <template v-if="board.latest_attempt.failed_keywords.length">
            ，失败词：{{ board.latest_attempt.failed_keywords.join(' / ') }}
          </template>
          。{{ board.run ? '当前榜单仍保留最近一次完整成功样本。' : '当前分区尚无可用完整样本。' }}
        </span>
      </div>
      <RouterLink to="/models?tab=collection" class="btn btn-sm">查看运行日志</RouterLink>
    </div>

    <div
      v-else-if="board?.latest_attempt?.status === 'partial' && board?.data_status === 'stale'"
      class="banner banner-warning"
    >
      <div class="row-wrap">
        <AlertTriangle :size="16" />
        <span>
          <strong>最近一次仅获得部分样本：</strong>
          批次 #{{ board.latest_attempt.id }}（{{ board.latest_attempt.source_name }}）未覆盖全部启用监控词，因此未替换当前正式榜单。
        </span>
      </div>
      <RouterLink to="/models?tab=collection" class="btn btn-sm">查看批次明细</RouterLink>
    </div>

    <div
      v-else-if="board?.data_status === 'stale' && board?.run"
      class="banner banner-warning"
    >
      <div class="row-wrap">
        <AlertTriangle :size="16" />
        <span>
          <strong>数据过期提醒：</strong>当前完整批次（{{ formatUtcDisplay(board.run.observed_at) }}）早于最近一次应执行的定时采集，请及时触发或导入更新样本。
        </span>
      </div>
      <RouterLink to="/models?tab=collection" class="btn btn-sm">前往采集设置</RouterLink>
    </div>

    <div v-if="board?.run" class="banner banner-info">
      <div class="row-wrap">
        <Info :size="15" />
        <span>
          当前计算批次：<strong>#{{ board.run.id }}</strong> · {{ board.run.source_name }} ·
          {{ formatUtcDisplay(board.run.observed_at) }}（{{ board.run.observation_count }} 条观察）
        </span>
        <span
          class="badge"
          :class="board.run.dataset === 'demo' ? 'badge-demo' : 'badge-neutral'"
        >
          {{ datasetLabel(board.run.dataset) }}
        </span>
      </div>
      <span class="muted-inline">
        正式排名门槛：有效样本 ≥ 3 且想要合计 ≥ 5
      </span>
    </div>

    <!-- Empty state on fresh install (no models) -->
    <section v-if="isCompletelyEmpty" class="empty-state">
      <h3>工作台还没有监控模型与商品样本</h3>
      <p>
        你可以一键创建 5 个示例 AI 模型并拉取 Day 1 离线市场样本体验完整选品流程，或前往配置自己的监控模型并导入 CSV / JSON 文件。
      </p>
      <div class="row-wrap" style="justify-content: center">
        <button
          type="button"
          class="btn btn-primary"
          :disabled="actionBusy"
          @click="handleInitDemoWorkspace"
        >
          <Sparkles :size="15" />
          一键初始化演示模型并采集 Day 1
        </button>
        <button type="button" class="btn" @click="router.push('/models?tab=models')">
          <Database :size="15" />
          前往模型与采集设置
        </button>
      </div>
    </section>

    <template v-else-if="board">
      <!-- Empty batch banner when models exist but current dataset has no complete run -->
      <section v-if="isDatasetEmpty" class="banner banner-warning">
        <div class="row-wrap">
          <Info :size="15" />
          <span>
            「{{ datasetLabel(activeDataset) }}」分区尚无完整成功的采集或导入批次，下方模型均处于观察区等待样本。
          </span>
        </div>
        <div class="row-wrap">
          <button
            type="button"
            class="btn btn-sm"
            @click="switchDataset(activeDataset === 'market' ? 'demo' : 'market')"
          >
            切换到{{ activeDataset === 'market' ? '演示数据' : '市场样本' }}
          </button>
          <button
            v-if="firstAvailableSource"
            type="button"
            class="btn btn-sm"
            :disabled="actionBusy"
            @click="handleTriggerSelectedCapture"
          >
            立即执行采集
          </button>
          <RouterLink to="/models?tab=collection" class="btn btn-primary btn-sm">去导入样本</RouterLink>
        </div>
      </section>

      <!-- Filter Bar -->
      <section class="panel panel-body">
        <div class="filter-grid">
          <div class="search-wrap">
            <Search :size="15" class="search-icon" />
            <input
              v-model="searchQuery"
              type="search"
              class="input search-input"
              placeholder="搜索模型名、别名或监控词..."
            />
          </div>
          <select v-model="categoryFilter" class="select" aria-label="按类别筛选">
            <option value="">全部类别</option>
            <option value="llm">大模型</option>
            <option value="video_generation">视频生成</option>
            <option value="other">其他</option>
          </select>
          <select v-model="integratedFilter" class="select" aria-label="按接入状态筛选">
            <option value="">全部接入状态</option>
            <option value="connected">仅看我方已接入</option>
            <option value="not_connected">仅看未接入（观察方向）</option>
          </select>
          <button
            type="button"
            class="btn"
            @click="
              searchQuery = '';
              categoryFilter = '';
              integratedFilter = '';
            "
          >
            重置筛选
          </button>
        </div>
      </section>

      <!-- Formal Ranked Board -->
      <section class="panel">
        <div class="panel-header">
          <div class="row-wrap">
            <h2 class="panel-title">正式机会排名（{{ filteredRanked.length }}）</h2>
            <span class="badge badge-neutral">排序：不同卖家数 ↑ → 平均想要数 ↓</span>
          </div>
          <span class="muted-inline">接入状态不影响市场排名，仅用于区分今天能否立即试卖</span>
        </div>

        <div v-if="!filteredRanked.length" class="panel-body">
          <p class="muted-inline" style="margin: 0">
            当前筛选条件下暂无满足门槛的模型。请查看下方观察区，或先在「模型与采集设置」补充完整覆盖的样本。
          </p>
        </div>

        <div v-else class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>排名</th>
                <th>模型与类别</th>
                <th>我方接入状态</th>
                <th class="num-col">卖家数（样本）</th>
                <th class="num-col">有效 / 总样本</th>
                <th class="num-col">平均想要 / 合计</th>
                <th class="num-col">标价区间（样本）</th>
                <th>证据</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="{ entry, rank } in filteredRanked" :key="entry.model_id">
                <td>
                  <span
                    class="badge tabular"
                    :class="rank === 1 ? 'badge-accent-solid' : 'badge-primary-solid'"
                  >
                    #{{ rank }}
                  </span>
                </td>
                <td>
                  <div class="row-wrap">
                    <strong>{{ entry.name }}</strong>
                    <span class="badge badge-neutral">{{ categoryLabel(entry.category) }}</span>
                    <span v-if="activeDataset === 'demo'" class="badge badge-demo">演示</span>
                  </div>
                </td>
                <td>
                  <div class="row-wrap">
                    <span
                      class="badge"
                      :class="entry.integration_status === 'connected' ? 'badge-success' : 'badge-neutral'"
                    >
                      {{
                        entry.integration_status === 'connected'
                          ? '已接入（可准备试卖）'
                          : '未接入（市场观察）'
                      }}
                    </span>
                    <span
                      v-if="
                        entry.integration_status === 'connected' &&
                        modelsById[entry.model_id] &&
                        !modelsById[entry.model_id].offer_complete
                      "
                      class="badge badge-warning"
                    >
                      待补交付方案
                    </span>
                  </div>
                </td>
                <td class="num-col">
                  <strong>{{ entry.seller_count }}</strong>
                </td>
                <td class="num-col">
                  <span class="tabular">{{ entry.valid_sample_count }} / {{ entry.sample_item_count }}</span>
                </td>
                <td class="num-col">
                  <MetricValue :value="entry.mean_want_count" kind="decimal" />
                  <span class="muted-inline">
                    / <MetricValue :value="entry.want_total" />
                  </span>
                </td>
                <td class="num-col">
                  <template v-if="entry.price_range_fen !== null">
                    <span class="tabular">
                      {{ formatFenYuanText(entry.price_range_fen[0]) }} –
                      {{ formatFenYuanText(entry.price_range_fen[1]) }}
                    </span>
                  </template>
                  <MetricValue v-else :value="null" missing-label="缺标价" />
                </td>
                <td>
                  <button
                    type="button"
                    class="btn btn-sm"
                    @click="openDrawer(entry.model_id)"
                  >
                    <Eye :size="14" />
                    证据
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <!-- Observation Zone on the SAME page -->
      <section class="panel">
        <div class="panel-header">
          <div class="row-wrap">
            <h2 class="panel-title">观察区（{{ filteredWatching.length }}）</h2>
            <span class="badge badge-warning">样本不足或未达门槛，暂不进正式排名</span>
          </div>
          <span class="muted-inline">避免把数据缺失或低样本误读为“市场没需求”</span>
        </div>

        <div v-if="!filteredWatching.length" class="panel-body">
          <p class="muted-inline" style="margin: 0">当前筛选条件下无观察区模型。</p>
        </div>

        <div v-else class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>模型与接入状态</th>
                <th class="num-col">有效 / 总样本</th>
                <th class="num-col">卖家数（样本）</th>
                <th class="num-col">已知想要合计</th>
                <th>留在观察区原因</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="obs in filteredWatching" :key="obs.model_id">
                <td>
                  <div class="row-wrap">
                    <strong>{{ obs.name }}</strong>
                    <span class="badge badge-neutral">{{ categoryLabel(obs.category) }}</span>
                    <span
                      class="badge"
                      :class="obs.integration_status === 'connected' ? 'badge-success' : 'badge-neutral'"
                    >
                      {{ obs.integration_status === 'connected' ? '已接入' : '未接入' }}
                    </span>
                  </div>
                </td>
                <td class="num-col tabular">{{ obs.valid_sample_count }} / {{ obs.sample_item_count }}</td>
                <td class="num-col tabular">{{ obs.seller_count }}</td>
                <td class="num-col">
                  <MetricValue :value="obs.want_total" />
                </td>
                <td>
                  <div class="row-wrap">
                    <span v-for="code in obs.reason_codes" :key="code" class="badge badge-warning">
                      {{ reasonCodeLabel(code) }}
                    </span>
                  </div>
                </td>
                <td>
                  <button
                    type="button"
                    class="btn btn-sm"
                    :disabled="!board.run"
                    @click="openDrawer(obs.model_id)"
                  >
                    <Eye :size="14" />
                    查看样本
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>

    <ModelEvidenceDrawer
      :model-id="activeDrawerModelId"
      :run-id="pinnedDrawerRunId"
      :dataset="activeDataset"
      :model="activeDrawerModelId ? modelsById[activeDrawerModelId] ?? null : null"
      :run="pinnedDrawerRun"
      @close="closeDrawer"
    />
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
  padding: 5px 12px;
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

.filter-grid {
  display: grid;
  grid-template-columns: minmax(220px, 1.4fr) repeat(2, minmax(160px, 1fr)) auto;
  gap: var(--space-3);
  align-items: center;
}

.search-wrap {
  position: relative;
}

.search-icon {
  position: absolute;
  left: 10px;
  top: 50%;
  transform: translateY(-50%);
  color: var(--muted);
  pointer-events: none;
}

.search-input {
  padding-left: 32px;
}

.muted-inline {
  font-size: 12px;
  color: var(--muted);
}

@media (max-width: 1024px) {
  .filter-grid {
    grid-template-columns: 1fr 1fr;
  }
}
</style>

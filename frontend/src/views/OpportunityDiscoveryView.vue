<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';
import {
  AlertTriangle,
  ArrowRight,
  Brain,
  ChevronDown,
  ChevronRight,
  Copy,
  ExternalLink,
  Flame,
  Layers,
  Plus,
  Radar,
  RefreshCw,
  Save,
  ShieldAlert,
  Sparkles,
  TrendingUp,
  Wand2,
  X,
} from 'lucide-vue-next';
import { ApiError, api } from '@/api/client';
import { useToast } from '@/composables/useToast';
import {
  formatApiError,
  formatFenYuanText,
  formatUtcDisplay,
} from '@/utils/format';
import type {
  DiscoveryAiBriefV1,
  DiscoveryBusinessModelV1,
  DiscoveryModelHeatV1,
  DiscoveryModelStatusV1,
  DiscoveryRecommendedModelV1,
  DiscoveryRiskLevelV1,
  DiscoveryRisingListingV1,
  DiscoveryTopItemV1,
  ModelCategoryV1,
  ModelV1,
  OpportunityDiscoveryV1,
  RewriteSimilarResponseV1,
  RewriteStyle,
} from '@/types/api';
import MetricValue from '@/components/MetricValue.vue';

const emit = defineEmits<{
  'status-changed': [];
}>();

const router = useRouter();
const { push } = useToast();

const windowDays = ref<7 | 14>(7);
const loading = ref(true);
const refreshing = ref(false);
const loadError = ref('');
const discovery = ref<OpportunityDiscoveryV1 | null>(null);

const aiBrief = ref<DiscoveryAiBriefV1 | null>(null);
const aiBriefLoading = ref(false);
const aiBriefError = ref('');

const addingModelKey = ref<string | null>(null);
const monitoredModels = ref<ModelV1[]>([]);

const rewriteOpen = ref(false);
const rewriteBusy = ref(false);
const rewriteSaveBusy = ref(false);
const rewritePlaybookBusy = ref(false);
const rewriteError = ref('');
const rewriteResult = ref<RewriteSimilarResponseV1 | null>(null);
const savedDraftInfo = ref<{ draft_id: string; version_label: string; model_id: string } | null>(null);

const rewriteForm = reactive<{
  source_item_id: string | null;
  source_title: string;
  source_description: string;
  source_price_fen: number | null;
  source_want_count: number | null;
  source_view_count: number | null;
  business_model_label: string;
  detected_models: string[];
  user_need: string;
  style: RewriteStyle;
  target_model_id: string;
}>({
  source_item_id: null,
  source_title: '',
  source_description: '',
  source_price_fen: null,
  source_want_count: null,
  source_view_count: null,
  business_model_label: '',
  detected_models: [],
  user_need: '',
  style: 'balanced',
  target_model_id: '',
});

const editableRewrite = reactive({
  title: '',
  body: '',
  selling_points_text: '',
  cover_layout_notes: '',
});

const REWRITE_PRESETS = [
  '保留爆款钩子与搜词，替换为我方真实价格与交付方式，合规不夸大',
  '做成新手友好版实操教程/提示词资料包，明码标价并强调省心上手',
  '改写为高并发/稳定代跑定制服务，突出出片质量与清晰售后边界',
  '突出「拍前私聊沟通需求」，过滤白嫖低价党，提升有效咨询转化',
];

type HeatSortKey = 'heat' | 'delta' | 'opportunity' | 'sellers';
const heatSort = ref<HeatSortKey>('heat');
const heatStatusFilter = ref<'all' | DiscoveryModelStatusV1>('all');

const expandedBizKeys = ref<Record<string, boolean>>({});

type SignalFilter = 'all' | '24h飙升' | '新起量黑马';
const signalFilter = ref<SignalFilter>('all');
const businessModelFilter = ref<string>('all');

const isEmptyState = computed(
  () => !loading.value && !loadError.value && (discovery.value?.summary.total_items ?? 0) === 0
);

const recommendedByName = computed(() => {
  const map = new Map<string, DiscoveryRecommendedModelV1>();
  for (const item of discovery.value?.recommended_models_to_launch ?? []) {
    map.set(item.model_name.toLowerCase(), item);
  }
  return map;
});

const sortedModelHeatBoard = computed(() => {
  const rows = [...(discovery.value?.model_heat_board ?? [])];
  const filtered =
    heatStatusFilter.value === 'all'
      ? rows
      : rows.filter((row) => row.status === heatStatusFilter.value);

  filtered.sort((a, b) => {
    switch (heatSort.value) {
      case 'delta':
        return (
          b.want_delta_24h_total - a.want_delta_24h_total ||
          b.heat_score - a.heat_score ||
          b.want_total - a.want_total
        );
      case 'opportunity':
        return (
          b.opportunity_score - a.opportunity_score ||
          b.want_delta_24h_total - a.want_delta_24h_total ||
          b.want_total - a.want_total
        );
      case 'sellers': {
        const sa = a.seller_count > 0 ? a.seller_count : Number.MAX_SAFE_INTEGER;
        const sb = b.seller_count > 0 ? b.seller_count : Number.MAX_SAFE_INTEGER;
        return sa - sb || b.want_total - a.want_total || b.heat_score - a.heat_score;
      }
      case 'heat':
      default:
        return (
          b.heat_score - a.heat_score ||
          b.want_delta_24h_total - a.want_delta_24h_total ||
          b.want_total - a.want_total
        );
    }
  });
  return filtered;
});

const businessModelOptions = computed(() => {
  const options = new Map<string, string>();
  for (const bm of discovery.value?.business_models ?? []) {
    if (bm.item_count > 0) {
      options.set(bm.key, bm.label);
    }
  }
  for (const item of discovery.value?.rising_listings ?? []) {
    if (item.business_model && !options.has(item.business_model)) {
      options.set(item.business_model, item.business_model_label || item.business_model);
    }
  }
  return Array.from(options.entries()).map(([key, label]) => ({ key, label }));
});

const filteredRisingListings = computed(() => {
  const items = discovery.value?.rising_listings ?? [];
  return items.filter((item) => {
    if (signalFilter.value !== 'all' && item.signal_tag !== signalFilter.value) {
      return false;
    }
    if (businessModelFilter.value !== 'all' && item.business_model !== businessModelFilter.value) {
      return false;
    }
    return true;
  });
});

function discoveryCategoryLabel(category: string): string {
  switch (category) {
    case 'llm':
      return '大模型';
    case 'video_generation':
      return '视频生成';
    case 'image_generation':
      return '图像生成';
    case 'coding_agent':
      return '编程 / Agent';
    default:
      return '其他';
  }
}

function mapCategoryForModelCreate(category: string): ModelCategoryV1 {
  if (category === 'video_generation' || category === 'image_generation') {
    return 'video_generation';
  }
  return 'llm';
}

function statusMeta(status: DiscoveryModelStatusV1): { label: string; cls: string } {
  switch (status) {
    case 'connected':
      return { label: '已接入', cls: 'badge-success' };
    case 'monitored':
      return { label: '已监控未接入', cls: 'badge-info' };
    case 'unmonitored':
    default:
      return { label: '未监控新机会', cls: 'badge-accent-solid' };
  }
}

function riskMeta(risk: DiscoveryRiskLevelV1): { label: string; cls: string } {
  switch (risk) {
    case 'high':
      return { label: '高风险预警', cls: 'badge-danger' };
    case 'medium':
      return { label: '中风险', cls: 'badge-warning' };
    case 'low':
    default:
      return { label: '低风险', cls: 'badge-success' };
  }
}

function fitMeta(fit: string): { label: string; cls: string } {
  if (fit === 'high') {
    return { label: '高匹配度', cls: 'badge-success' };
  }
  return { label: '可拓展方向', cls: 'badge-info' };
}

function signalTagClass(tag: string): string {
  if (tag === '24h飙升') return 'badge-accent-solid';
  if (tag === '新起量黑马') return 'badge-info';
  return 'badge-neutral';
}

function generatorSourceLabel(source: string): string {
  const lower = source.toLowerCase();
  if (!source || lower.includes('heuristic') || lower.includes('fallback') || lower.includes('rule')) {
    return '规则引擎汇总';
  }
  return `AI 研判 · ${source}`;
}

function formatSharePercent(ratio: number): string {
  const clamped = Math.max(0, Math.min(1, Number.isFinite(ratio) ? ratio : 0));
  return `${(clamped * 100).toFixed(1)}%`;
}

function shareBarWidth(ratio: number): string {
  const clamped = Math.max(0, Math.min(1, Number.isFinite(ratio) ? ratio : 0));
  return `${Math.round(clamped * 100)}%`;
}

function formatGrowthRate(rate: number | null): string {
  if (rate === null || !Number.isFinite(rate)) return '';
  return `+${Math.round(rate * 100)}%`;
}

function safeExternalUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  const trimmed = url.trim();
  if (/^https?:\/\//i.test(trimmed)) {
    return trimmed;
  }
  return null;
}

function toggleBizExpand(key: string) {
  expandedBizKeys.value = {
    ...expandedBizKeys.value,
    [key]: !expandedBizKeys.value[key],
  };
}

async function copyKeyword(keyword: string) {
  try {
    await navigator.clipboard.writeText(keyword);
    push(`已复制搜索词「${keyword}」`, 'success');
  } catch {
    push(`搜索词：${keyword}`, 'info');
  }
}

async function loadDiscovery(days: 7 | 14 = windowDays.value, silent = false) {
  if (!silent) {
    if (discovery.value) {
      refreshing.value = true;
    } else {
      loading.value = true;
    }
  }
  loadError.value = '';
  try {
    discovery.value = await api.getOpportunityDiscoveryV1(days);
  } catch (err) {
    loadError.value = formatApiError(err, '加载商机雷达数据失败');
    push(loadError.value, 'error');
  } finally {
    loading.value = false;
    refreshing.value = false;
  }
}

async function switchWindow(days: 7 | 14) {
  if (windowDays.value === days) return;
  windowDays.value = days;
  aiBrief.value = null;
  aiBriefError.value = '';
  await loadDiscovery(days);
}

async function handleGenerateAiBrief() {
  if (aiBriefLoading.value) return;
  aiBriefLoading.value = true;
  aiBriefError.value = '';
  try {
    aiBrief.value = await api.generateDiscoveryAiBriefV1({
      days: windowDays.value,
      use_ai: true,
    });
    push('AI 商业研判已生成', 'success');
  } catch (err) {
    aiBriefError.value = formatApiError(err, '生成 AI 商业研判失败');
    push(aiBriefError.value, 'error');
  } finally {
    aiBriefLoading.value = false;
  }
}

function dedupeStrings(items: string[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of items) {
    const trimmed = raw.trim();
    if (!trimmed) continue;
    const key = trimmed.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(trimmed);
  }
  return out;
}

async function handleAddModelToLibrary(payload: {
  key: string;
  model_name: string;
  category: string;
  suggested_aliases?: string[];
  suggested_keywords?: string[];
}) {
  if (addingModelKey.value) return;
  addingModelKey.value = payload.key;
  try {
    const rec = recommendedByName.value.get(payload.model_name.toLowerCase());
    const aliases = dedupeStrings(
      payload.suggested_aliases?.length
        ? payload.suggested_aliases
        : rec?.suggested_aliases ?? []
    );
    const keywords = dedupeStrings(
      payload.suggested_keywords?.length
        ? payload.suggested_keywords
        : rec?.suggested_keywords?.length
          ? rec.suggested_keywords
          : [payload.model_name]
    );
    await api.createModelV1({
      name: payload.model_name.trim(),
      category: mapCategoryForModelCreate(payload.category),
      aliases,
      keywords: keywords.length ? keywords : [payload.model_name.trim()],
      monitoring_enabled: true,
      integration_status: 'not_connected',
    });
    push(`已将「${payload.model_name}」加入模型库并开启监控`, 'success');
    await loadDiscovery(windowDays.value, true);
    emit('status-changed');
  } catch (err) {
    if (err instanceof ApiError && err.status === 409) {
      push(`「${payload.model_name}」已在模型库中，已为您同步最新状态`, 'info');
      await loadDiscovery(windowDays.value, true);
      emit('status-changed');
    } else {
      push(formatApiError(err, `加入「${payload.model_name}」失败`), 'error');
    }
  } finally {
    addingModelKey.value = null;
  }
}

function goConfigureOffer(modelId: string | null) {
  if (modelId) {
    void router.push({ path: '/models', query: { tab: 'models', editModelId: modelId } });
  } else {
    void router.push({ path: '/models', query: { tab: 'models' } });
  }
}

function goDrafts(modelId: string | null) {
  if (modelId) {
    void router.push({ path: '/drafts', query: { modelId } });
  } else {
    void router.push('/drafts');
  }
}

function addFromRecommended(rec: DiscoveryRecommendedModelV1) {
  void handleAddModelToLibrary({
    key: `rec:${rec.model_name}`,
    model_name: rec.model_name,
    category: rec.category,
    suggested_aliases: rec.suggested_aliases,
    suggested_keywords: rec.suggested_keywords,
  });
}

function addFromHeatRow(row: DiscoveryModelHeatV1) {
  void handleAddModelToLibrary({
    key: `heat:${row.model_key}`,
    model_name: row.model_name,
    category: row.category,
    suggested_keywords: row.suggested_keywords,
  });
}

function isModelAdding(modelName: string, modelKey?: string): boolean {
  if (!addingModelKey.value) return false;
  return (
    addingModelKey.value === `rec:${modelName}` ||
    (modelKey !== undefined && addingModelKey.value === `heat:${modelKey}`)
  );
}

function formatPriceRange(bm: DiscoveryBusinessModelV1): string {
  if (!bm.price_range_fen) return '';
  return `${formatFenYuanText(bm.price_range_fen[0])}–${formatFenYuanText(bm.price_range_fen[1])}`;
}

function matchTargetModelId(detectedModels: string[]): string {
  if (!detectedModels.length || !monitoredModels.value.length) return '';
  for (const dm of detectedModels) {
    const parts = dm
      .split('/')
      .map((s) => s.trim().toLowerCase())
      .filter(Boolean);
    const found = monitoredModels.value.find((m) => {
      const hay = [m.name, ...m.aliases].join(' ').toLowerCase();
      return parts.some((p) => hay.includes(p));
    });
    if (found) return found.id;
  }
  return '';
}

function openRewriteDrawer(source?: {
  item_id?: string | null;
  title?: string;
  price_fen?: number | null;
  want_count?: number | null;
  view_count?: number | null;
  business_model_label?: string;
  detected_models?: string[];
}) {
  rewriteError.value = '';
  rewriteResult.value = null;
  savedDraftInfo.value = null;
  rewriteForm.source_item_id = source?.item_id ?? null;
  rewriteForm.source_title = source?.title ?? '';
  rewriteForm.source_description = '';
  rewriteForm.source_price_fen = source?.price_fen ?? null;
  rewriteForm.source_want_count = source?.want_count ?? null;
  rewriteForm.source_view_count = source?.view_count ?? null;
  rewriteForm.business_model_label = source?.business_model_label ?? '';
  rewriteForm.detected_models = source?.detected_models ?? [];
  rewriteForm.target_model_id = matchTargetModelId(rewriteForm.detected_models);
  if (!rewriteForm.user_need) {
    rewriteForm.user_need = REWRITE_PRESETS[0];
  }
  editableRewrite.title = '';
  editableRewrite.body = '';
  editableRewrite.selling_points_text = '';
  editableRewrite.cover_layout_notes = '';
  rewriteOpen.value = true;
}

function openRewriteFromRising(item: DiscoveryRisingListingV1) {
  openRewriteDrawer({
    item_id: item.item_id,
    title: item.title,
    price_fen: item.price_fen,
    want_count: item.want_count,
    view_count: item.view_count,
    business_model_label: item.business_model_label,
    detected_models: item.detected_models,
  });
}

function openRewriteFromBizItem(bm: DiscoveryBusinessModelV1, item: DiscoveryTopItemV1) {
  openRewriteDrawer({
    item_id: item.item_id,
    title: item.title,
    price_fen: item.price_fen,
    want_count: item.want_count,
    business_model_label: bm.label,
    detected_models: [],
  });
}

async function handleRunViralRewrite() {
  if (rewriteBusy.value) return;
  if (rewriteForm.source_title.trim().length < 2) {
    rewriteError.value = '请先填写要模仿的爆款标题（至少 2 个字）';
    return;
  }
  if (rewriteForm.user_need.trim().length < 2) {
    rewriteError.value = '请填写你的改写需求（比如目标价格、交付方式或想主打的卖点）';
    return;
  }
  rewriteBusy.value = true;
  rewriteError.value = '';
  savedDraftInfo.value = null;
  try {
    const res = await api.rewriteSimilarViralV1({
      source_item_id: rewriteForm.source_item_id,
      source_title: rewriteForm.source_title.trim(),
      source_description: rewriteForm.source_description.trim(),
      source_price_fen: rewriteForm.source_price_fen,
      source_want_count: rewriteForm.source_want_count,
      source_view_count: rewriteForm.source_view_count,
      business_model_label: rewriteForm.business_model_label,
      detected_models: rewriteForm.detected_models,
      user_need: rewriteForm.user_need.trim(),
      style: rewriteForm.style,
      target_model_id: rewriteForm.target_model_id || null,
      use_ai: true,
    });
    rewriteResult.value = res;
    editableRewrite.title = res.title;
    editableRewrite.body = res.body;
    editableRewrite.selling_points_text = res.selling_points.join('\n');
    editableRewrite.cover_layout_notes = res.cover_layout_notes;
    push('AI Agent 已完成爆款拆解并生成同款文案', 'success');
  } catch (err) {
    rewriteError.value = formatApiError(err, 'AI 改同款失败');
    push(rewriteError.value, 'error');
  } finally {
    rewriteBusy.value = false;
  }
}

async function handleSaveRewrittenToDraft() {
  if (!rewriteForm.target_model_id || !rewriteResult.value || rewriteSaveBusy.value) return;
  rewriteSaveBusy.value = true;
  try {
    const points = editableRewrite.selling_points_text
      .split('\n')
      .map((s) => s.trim())
      .filter(Boolean);
    const saved = await api.saveRewrittenDraftV1({
      model_id: rewriteForm.target_model_id,
      title: editableRewrite.title.trim(),
      description: editableRewrite.body.trim(),
      selling_points: points,
      cover_layout_notes: editableRewrite.cover_layout_notes.trim(),
      generator_source: rewriteResult.value.generator_source,
    });
    savedDraftInfo.value = {
      draft_id: saved.draft_id,
      version_label: saved.version_label,
      model_id: saved.model_id,
    };
    push(`已保存为 ${saved.version_label} 草稿`, 'success');
  } catch (err) {
    push(formatApiError(err, '保存到草稿箱失败'), 'error');
  } finally {
    rewriteSaveBusy.value = false;
  }
}

async function handleSaveBreakdownToPlaybook() {
  if (!rewriteForm.target_model_id || !rewriteResult.value || rewritePlaybookBusy.value) return;
  rewritePlaybookBusy.value = true;
  try {
    const bd = rewriteResult.value.breakdown;
    await api.addPlaybookRuleV1(rewriteForm.target_model_id, {
      rule_type: 'title_formula',
      content: `借鉴爆款结构：${bd.hook_analysis}｜搜词布局：${bd.keyword_layout}`.slice(0, 480),
      evidence_summary: `来自爆款：${rewriteForm.source_title.slice(0, 80)}`,
    });
    push('已将该爆款拆解经验沉淀到 Agent 进化记忆库', 'success');
  } catch (err) {
    push(formatApiError(err, '沉淀到记忆库失败'), 'error');
  } finally {
    rewritePlaybookBusy.value = false;
  }
}

async function copyRewriteText(text: string, label: string) {
  try {
    await navigator.clipboard.writeText(text);
    push(`已复制${label}`, 'success');
  } catch {
    push('浏览器剪贴板受限，请手动框选复制', 'error');
  }
}

async function loadMonitoredModels() {
  try {
    const res = await api.getModelsV1();
    monitoredModels.value = res.items;
  } catch {
    // non-blocking for discovery view
  }
}

onMounted(() => {
  void loadDiscovery(windowDays.value);
  void loadMonitoredModels();
});
</script>

<template>
  <div class="stack-md">
    <!-- Page Header -->
    <header class="page-header">
      <div>
        <h1 class="page-title">商机雷达</h1>
        <p class="page-subtitle">
          自动汇总闲鱼探索样本，识别<strong>高增速黑马商品</strong>、<strong>未监控 AI 新模型热度</strong>与<strong>可拓展 AI 商业模式</strong>，辅助判断先上什么模型、拓展什么服务。
        </p>
      </div>
      <div class="row-wrap">
        <div class="tab-bar" role="group" aria-label="时间窗口选择">
          <button
            type="button"
            class="tab-btn"
            :class="{ active: windowDays === 7 }"
            :disabled="loading || refreshing"
            @click="switchWindow(7)"
          >
            近 7 天
          </button>
          <button
            type="button"
            class="tab-btn"
            :class="{ active: windowDays === 14 }"
            :disabled="loading || refreshing"
            @click="switchWindow(14)"
          >
            近 14 天
          </button>
        </div>

        <button
          type="button"
          class="btn"
          :disabled="loading || refreshing"
          @click="loadDiscovery(windowDays)"
        >
          <RefreshCw :size="14" :class="{ spin: refreshing }" />
          {{ refreshing ? '刷新中...' : '刷新数据' }}
        </button>

        <button
          type="button"
          class="btn"
          @click="openRewriteDrawer()"
        >
          <Wand2 :size="14" />
          粘贴爆款改同款
        </button>

        <button
          type="button"
          class="btn btn-primary"
          :disabled="loading || aiBriefLoading || isEmptyState"
          @click="handleGenerateAiBrief"
        >
          <Sparkles :size="14" />
          {{ aiBriefLoading ? '正在生成研判...' : 'AI 生成商业研判' }}
        </button>
      </div>
    </header>

    <!-- Initial Loading State -->
    <section v-if="loading && !discovery" class="panel panel-body loading-box">
      <RefreshCw :size="16" class="spin" />
      <span>正在汇总最近 {{ windowDays }} 天的闲鱼探索信号...</span>
    </section>

    <!-- Error State -->
    <section v-else-if="loadError && !discovery" class="banner banner-danger">
      <div class="row-wrap">
        <AlertTriangle :size="16" />
        <span>{{ loadError }}</span>
      </div>
      <button type="button" class="btn btn-sm" @click="loadDiscovery(windowDays)">重新加载</button>
    </section>

    <!-- Graceful Empty State -->
    <section v-else-if="isEmptyState" class="empty-state">
      <div class="empty-icon" aria-hidden="true">
        <Radar :size="26" />
      </div>
      <h3>近 {{ windowDays }} 天还没有自动探索采集到的闲鱼市场样本</h3>
      <p>
        请打开 Edge 浏览器扩展 → 切换到<strong>「商机探索」</strong>→ 点击<strong>「一键自动探索」</strong>，扩展将安全巡航热门 AI 模型与服务搜索词并实时回传到此雷达。
      </p>
      <div class="row-wrap" style="justify-content: center">
        <button type="button" class="btn btn-primary" @click="loadDiscovery(windowDays)">
          <RefreshCw :size="14" />
          刷新检查新样本
        </button>
        <button
          v-if="windowDays === 7"
          type="button"
          class="btn"
          @click="switchWindow(14)"
        >
          查看近 14 天样本
        </button>
        <button type="button" class="btn" @click="router.push('/models?tab=collection')">
          前往采集与导入设置
        </button>
      </div>
    </section>

    <!-- Main Discovery Dashboard -->
    <template v-else-if="discovery">
      <!-- KPI Summary Strip -->
      <section class="kpi-grid" aria-label="商机雷达核心指标">
        <div class="panel-subtle kpi-card">
          <div class="kpi-label">总观测样本数</div>
          <div class="kpi-value tabular">{{ discovery.summary.total_items }}</div>
          <div class="kpi-sub">
            近 {{ discovery.window_days }} 天 · {{ discovery.summary.total_sources }} 个来源
          </div>
        </div>

        <div class="panel-subtle kpi-card">
          <div class="kpi-label">识别 AI 模型数</div>
          <div class="kpi-value tabular">{{ discovery.summary.detected_models_count }}</div>
          <div class="kpi-sub">已入库与新发现模型合计</div>
        </div>

        <div
          class="panel-subtle kpi-card"
          :class="{ 'kpi-card-highlight': discovery.summary.unmonitored_opportunity_models > 0 }"
        >
          <div class="kpi-label">未监控新机会模型</div>
          <div class="kpi-value tabular" :class="{ 'kpi-value-accent': discovery.summary.unmonitored_opportunity_models > 0 }">
            {{ discovery.summary.unmonitored_opportunity_models }}
          </div>
          <div class="kpi-sub">支持下方一键加入模型库</div>
        </div>

        <div class="panel-subtle kpi-card">
          <div class="kpi-label">24h 有增长商品</div>
          <div class="kpi-value tabular">{{ discovery.summary.items_with_growth }}</div>
          <div class="kpi-sub">近期想要人数出现净增</div>
        </div>

        <div class="panel-subtle kpi-card">
          <div class="kpi-label">识别商业模式数</div>
          <div class="kpi-value tabular">{{ discovery.summary.business_models_count }}</div>
          <div class="kpi-sub">更新于 {{ formatUtcDisplay(discovery.generated_at) }}</div>
        </div>
      </section>

      <!-- AI Brief Error Banner -->
      <div v-if="aiBriefError" class="banner banner-danger">
        <div class="row-wrap">
          <AlertTriangle :size="15" />
          <span>{{ aiBriefError }}</span>
        </div>
        <button type="button" class="btn btn-sm" @click="handleGenerateAiBrief">重试生成</button>
      </div>

      <!-- Optional AI Commercial Brief Card -->
      <section v-if="aiBrief" class="panel ai-brief-panel" aria-label="AI 商业研判">
        <div class="panel-header ai-brief-header">
          <div class="row-wrap">
            <Sparkles :size="16" class="icon-primary" />
            <h2 class="panel-title">AI 商业研判</h2>
            <span class="badge badge-info">{{ generatorSourceLabel(aiBrief.generator_source) }}</span>
          </div>
          <div class="row-wrap">
            <button
              type="button"
              class="btn btn-sm"
              :disabled="aiBriefLoading"
              @click="handleGenerateAiBrief"
            >
              <RefreshCw :size="13" :class="{ spin: aiBriefLoading }" />
              重新研判
            </button>
            <button
              type="button"
              class="btn btn-ghost btn-sm"
              aria-label="收起 AI 商业研判"
              @click="aiBrief = null"
            >
              <X :size="15" />
            </button>
          </div>
        </div>

        <div class="panel-body stack-md">
          <p class="ai-headline">{{ aiBrief.headline }}</p>

          <div class="ai-brief-grid">
            <div class="ai-brief-col">
              <h3 class="ai-col-title">优先上线模型建议</h3>
              <ul v-if="aiBrief.model_launch_advice.length" class="ai-list">
                <li v-for="(line, idx) in aiBrief.model_launch_advice" :key="`m-${idx}`">{{ line }}</li>
              </ul>
              <p v-else class="muted-inline">暂无额外模型建议</p>
            </div>

            <div class="ai-brief-col">
              <h3 class="ai-col-title">服务拓展建议</h3>
              <ul v-if="aiBrief.service_expansion_advice.length" class="ai-list">
                <li v-for="(line, idx) in aiBrief.service_expansion_advice" :key="`s-${idx}`">{{ line }}</li>
              </ul>
              <p v-else class="muted-inline">暂无额外服务拓展建议</p>
            </div>

            <div class="ai-brief-col ai-brief-col-risk">
              <h3 class="ai-col-title ai-col-title-risk">
                <ShieldAlert :size="14" />
                合规与风险提醒
              </h3>
              <ul v-if="aiBrief.risk_reminders.length" class="ai-list">
                <li v-for="(line, idx) in aiBrief.risk_reminders" :key="`r-${idx}`">{{ line }}</li>
              </ul>
              <p v-else class="muted-inline">当前无高风险提示</p>
            </div>
          </div>

          <div v-if="aiBrief.next_explore_keywords.length" class="ai-keywords-row">
            <span class="meta-label">建议下一轮探索词：</span>
            <div class="row-wrap">
              <button
                v-for="kw in aiBrief.next_explore_keywords"
                :key="kw"
                type="button"
                class="keyword-chip"
                :title="`点击复制「${kw}」`"
                @click="copyKeyword(kw)"
              >
                <span>{{ kw }}</span>
                <Copy :size="11" />
              </button>
            </div>
          </div>
        </div>
      </section>

      <!-- Section 1: Two-column Decision Cards -->
      <section class="decision-grid" aria-label="核心上新与拓展决策">
        <!-- Left: Recommended Models to Launch -->
        <div class="panel">
          <div class="panel-header">
            <div class="row-wrap">
              <Flame :size="15" class="icon-accent" />
              <h2 class="panel-title">应该优先上哪些模型（{{ discovery.recommended_models_to_launch.length }}）</h2>
            </div>
            <span class="muted-inline">优先未监控 / 未接入高机会模型</span>
          </div>

          <div class="panel-body stack-sm">
            <p v-if="!discovery.recommended_models_to_launch.length" class="muted-inline" style="margin: 0">
              当前观测窗口内已识别模型均已覆盖，可通过扩展继续探索新关键词。
            </p>

            <article
              v-for="rec in discovery.recommended_models_to_launch"
              :key="`${rec.model_name}-${rec.status}`"
              class="decision-card"
            >
              <div class="decision-card-top">
                <div class="row-wrap">
                  <strong class="decision-name">{{ rec.model_name }}</strong>
                  <span class="badge badge-neutral">{{ discoveryCategoryLabel(rec.category) }}</span>
                  <span class="badge" :class="statusMeta(rec.status).cls">
                    {{ statusMeta(rec.status).label }}
                  </span>
                </div>

                <button
                  v-if="rec.status === 'unmonitored'"
                  type="button"
                  class="btn btn-primary btn-sm"
                  :disabled="addingModelKey !== null"
                  @click="addFromRecommended(rec)"
                >
                  <Plus :size="13" />
                  {{ isModelAdding(rec.model_name) ? '加入中...' : '一键加入模型库' }}
                </button>
                <button
                  v-else
                  type="button"
                  class="btn btn-sm"
                  @click="goConfigureOffer(rec.monitored_model_id)"
                >
                  去配置交付方案
                  <ArrowRight :size="13" />
                </button>
              </div>

              <div class="metric-pills">
                <span class="metric-pill tabular">总想要 <strong>{{ rec.want_total }}</strong></span>
                <span
                  class="metric-pill tabular"
                  :class="{ 'metric-pill-positive': rec.want_delta_24h_total > 0 }"
                >
                  24h 增量 <strong>{{ rec.want_delta_24h_total > 0 ? `+${rec.want_delta_24h_total}` : '0' }}</strong>
                </span>
                <span class="metric-pill tabular">卖家 <strong>{{ rec.seller_count }}</strong></span>
                <span class="metric-pill tabular">
                  中位价
                  <strong>
                    {{ rec.price_p50_fen !== null ? formatFenYuanText(rec.price_p50_fen) : '—' }}
                  </strong>
                </span>
              </div>

              <p class="decision-reason">{{ rec.reason }}</p>

              <div v-if="rec.suggested_keywords.length" class="row-wrap">
                <span class="meta-label">切入词：</span>
                <span
                  v-for="kw in rec.suggested_keywords.slice(0, 4)"
                  :key="kw"
                  class="badge badge-neutral"
                >
                  {{ kw }}
                </span>
              </div>
            </article>
          </div>
        </div>

        <!-- Right: Recommended Services to Expand -->
        <div class="panel">
          <div class="panel-header">
            <div class="row-wrap">
              <Layers :size="15" class="icon-primary" />
              <h2 class="panel-title">应该拓展哪些 AI 服务（{{ discovery.recommended_services_to_expand.length }}）</h2>
            </div>
            <span class="muted-inline">自动剔除高风险成品账号/拼车</span>
          </div>

          <div class="panel-body stack-sm">
            <p v-if="!discovery.recommended_services_to_expand.length" class="muted-inline" style="margin: 0">
              暂无足够的服务类样本，建议在扩展中开启「仅探 AI 商业模式」补充卖课/卖资料/代跑样本。
            </p>

            <article
              v-for="svc in discovery.recommended_services_to_expand"
              :key="svc.business_model_key"
              class="decision-card"
            >
              <div class="decision-card-top">
                <div class="row-wrap">
                  <strong class="decision-name">{{ svc.service_name }}</strong>
                  <span class="badge" :class="fitMeta(svc.fit_level).cls">
                    {{ fitMeta(svc.fit_level).label }}
                  </span>
                  <span class="badge" :class="riskMeta(svc.risk_level).cls">
                    {{ riskMeta(svc.risk_level).label }}
                  </span>
                </div>
              </div>

              <div class="metric-pills">
                <span class="metric-pill tabular">样本 <strong>{{ svc.item_count }}</strong></span>
                <span class="metric-pill tabular">总想要 <strong>{{ svc.want_total }}</strong></span>
                <span class="metric-pill tabular">
                  P50 中位价
                  <strong>
                    {{ svc.price_p50_fen !== null ? formatFenYuanText(svc.price_p50_fen) : '—' }}
                  </strong>
                </span>
              </div>

              <p class="decision-reason">{{ svc.reason }}</p>

              <div class="entry-tip">
                <strong>建议切入：</strong>{{ svc.suggested_entry }}
              </div>

              <div v-if="svc.example_titles.length" class="example-list">
                <div class="meta-label">同行高热示例：</div>
                <ul>
                  <li v-for="(title, idx) in svc.example_titles.slice(0, 3)" :key="idx">
                    {{ title }}
                  </li>
                </ul>
              </div>
            </article>
          </div>
        </div>
      </section>

      <!-- Emerging Snowball Keywords Strip (when available) -->
      <section v-if="discovery.emerging_keywords.length" class="panel-subtle panel-body emerging-strip">
        <div class="row-wrap" style="justify-content: space-between; margin-bottom: 8px">
          <div class="row-wrap">
            <strong style="font-size: 13px">滚雪球挖掘的新兴词</strong>
            <span class="muted-inline">从高想要标题自动提炼，点击可复制用于闲鱼或扩展搜索</span>
          </div>
          <span class="badge badge-neutral">{{ discovery.emerging_keywords.length }} 个候选词</span>
        </div>
        <div class="row-wrap">
          <button
            v-for="item in discovery.emerging_keywords"
            :key="`${item.keyword}-${item.category}`"
            type="button"
            class="keyword-chip"
            :title="`点击复制「${item.keyword}」（命中 ${item.item_hits} 条，想要权重 ${item.want_weight}）`"
            @click="copyKeyword(item.keyword)"
          >
            <span>{{ item.keyword }}</span>
            <span class="chip-meta tabular">{{ item.item_hits }}条</span>
          </button>
        </div>
      </section>

      <!-- Section 2: AI Model Heat Leaderboard -->
      <section class="panel" aria-label="AI 模型热度榜">
        <div class="panel-header">
          <div class="row-wrap">
            <h2 class="panel-title">AI 模型热度榜（{{ sortedModelHeatBoard.length }}）</h2>
            <div class="pill-group" role="group" aria-label="按模型监控状态筛选">
              <button
                type="button"
                class="pill-btn"
                :class="{ active: heatStatusFilter === 'all' }"
                @click="heatStatusFilter = 'all'"
              >
                全部
              </button>
              <button
                type="button"
                class="pill-btn"
                :class="{ active: heatStatusFilter === 'unmonitored' }"
                @click="heatStatusFilter = 'unmonitored'"
              >
                未监控新机会
              </button>
              <button
                type="button"
                class="pill-btn"
                :class="{ active: heatStatusFilter === 'monitored' }"
                @click="heatStatusFilter = 'monitored'"
              >
                已监控
              </button>
              <button
                type="button"
                class="pill-btn"
                :class="{ active: heatStatusFilter === 'connected' }"
                @click="heatStatusFilter = 'connected'"
              >
                已接入
              </button>
            </div>
          </div>

          <div class="row-wrap">
            <span class="meta-label">排序：</span>
            <div class="tab-bar" role="group" aria-label="模型热度榜排序">
              <button
                type="button"
                class="tab-btn"
                :class="{ active: heatSort === 'heat' }"
                @click="heatSort = 'heat'"
              >
                综合热度
              </button>
              <button
                type="button"
                class="tab-btn"
                :class="{ active: heatSort === 'delta' }"
                @click="heatSort = 'delta'"
              >
                24h 增速
              </button>
              <button
                type="button"
                class="tab-btn"
                :class="{ active: heatSort === 'opportunity' }"
                @click="heatSort = 'opportunity'"
              >
                机会分
              </button>
              <button
                type="button"
                class="tab-btn"
                :class="{ active: heatSort === 'sellers' }"
                @click="heatSort = 'sellers'"
              >
                卖家最少
              </button>
            </div>
          </div>
        </div>

        <div v-if="!sortedModelHeatBoard.length" class="panel-body">
          <p class="muted-inline" style="margin: 0">当前状态下暂无匹配的 AI 模型记录。</p>
        </div>

        <div v-else class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>模型与类别</th>
                <th>状态</th>
                <th class="num-col">样本数</th>
                <th class="num-col">卖家数</th>
                <th class="num-col">总想要 / 均想要</th>
                <th class="num-col">24h 增量</th>
                <th class="num-col">价格中位 (P25–P75)</th>
                <th class="num-col">热度 / 机会分</th>
                <th>推荐切入词</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in sortedModelHeatBoard" :key="row.model_key">
                <td>
                  <div class="row-wrap">
                    <strong>{{ row.model_name }}</strong>
                    <span class="badge badge-neutral">{{ discoveryCategoryLabel(row.category) }}</span>
                  </div>
                </td>
                <td>
                  <span class="badge" :class="statusMeta(row.status).cls">
                    {{ statusMeta(row.status).label }}
                  </span>
                </td>
                <td class="num-col">
                  <span class="tabular">{{ row.item_count }}</span>
                  <span v-if="row.new_item_count > 0" class="new-count-tag tabular">
                    +{{ row.new_item_count }}新
                  </span>
                </td>
                <td class="num-col tabular">{{ row.seller_count }}</td>
                <td class="num-col">
                  <strong class="tabular">{{ row.want_total }}</strong>
                  <span class="muted-inline tabular">
                    / <MetricValue :value="row.avg_want_count" kind="decimal" missing-label="—" />
                  </span>
                </td>
                <td class="num-col">
                  <span
                    v-if="row.want_delta_24h_total > 0"
                    class="badge badge-success tabular"
                  >
                    +{{ row.want_delta_24h_total }}
                  </span>
                  <span v-else class="muted-inline tabular">0</span>
                </td>
                <td class="num-col">
                  <template v-if="row.price_p50_fen !== null">
                    <div class="tabular">
                      <strong>{{ formatFenYuanText(row.price_p50_fen) }}</strong>
                    </div>
                    <div
                      v-if="row.price_p25_fen !== null && row.price_p75_fen !== null"
                      class="price-band tabular"
                    >
                      {{ formatFenYuanText(row.price_p25_fen) }}–{{ formatFenYuanText(row.price_p75_fen) }}
                    </div>
                  </template>
                  <MetricValue v-else :value="null" missing-label="缺标价" />
                </td>
                <td class="num-col tabular">
                  <span class="score-main">{{ row.heat_score.toFixed(1) }}</span>
                  <span class="muted-inline"> / {{ row.opportunity_score.toFixed(1) }}</span>
                </td>
                <td>
                  <div class="row-wrap">
                    <span
                      v-for="kw in row.suggested_keywords.slice(0, 2)"
                      :key="kw"
                      class="badge badge-neutral"
                    >
                      {{ kw }}
                    </span>
                    <span v-if="!row.suggested_keywords.length" class="muted-inline">—</span>
                  </div>
                </td>
                <td>
                  <button
                    v-if="row.status === 'unmonitored'"
                    type="button"
                    class="btn btn-primary btn-sm"
                    :disabled="addingModelKey !== null"
                    @click="addFromHeatRow(row)"
                  >
                    <Plus :size="13" />
                    {{ isModelAdding(row.model_name, row.model_key) ? '加入中...' : '加入模型库' }}
                  </button>
                  <button
                    v-else-if="row.status === 'monitored'"
                    type="button"
                    class="btn btn-sm"
                    @click="goConfigureOffer(row.monitored_model_id)"
                  >
                    去配置方案
                  </button>
                  <button
                    v-else
                    type="button"
                    class="btn btn-sm"
                    @click="goDrafts(row.monitored_model_id)"
                  >
                    去写草稿
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <!-- Section 3: AI Business Models Breakdown -->
      <section class="panel" aria-label="AI 商业模式拆解">
        <div class="panel-header">
          <div class="row-wrap">
            <h2 class="panel-title">AI 商业模式拆解（卖课 / 卖资料 / 代跑 / 模型额度 / 部署）</h2>
            <span class="badge badge-neutral">{{ discovery.business_models.length }} 类变现形态</span>
          </div>
          <span class="muted-inline">对比各变现方向的流量规模、客单中位与合规风险</span>
        </div>

        <div class="panel-body">
          <p v-if="!discovery.business_models.length" class="muted-inline" style="margin: 0">
            当前暂无商业模式分布样本。
          </p>

          <div v-else class="biz-grid">
            <article
              v-for="bm in discovery.business_models"
              :key="bm.key"
              class="biz-card"
              :class="{
                'biz-card-danger': bm.risk_level === 'high' && bm.item_count > 0,
                'biz-card-muted': bm.item_count === 0,
              }"
            >
              <div class="biz-card-head">
                <strong class="biz-title">{{ bm.label }}</strong>
                <span class="badge" :class="riskMeta(bm.risk_level).cls">
                  <AlertTriangle v-if="bm.risk_level === 'high'" :size="11" />
                  {{ riskMeta(bm.risk_level).label }}
                </span>
              </div>

              <p class="biz-desc">{{ bm.description }}</p>

              <div v-if="bm.risk_note" class="biz-risk-note" :class="{ 'is-high': bm.risk_level === 'high' }">
                {{ bm.risk_note }}
              </div>

              <div class="share-block">
                <div class="share-label-row">
                  <span class="muted-inline">样本占比</span>
                  <strong class="tabular">{{ formatSharePercent(bm.share_ratio) }}</strong>
                </div>
                <div class="share-track" aria-hidden="true">
                  <div
                    class="share-fill"
                    :class="{ 'share-fill-danger': bm.risk_level === 'high' }"
                    :style="{ width: shareBarWidth(bm.share_ratio) }"
                  />
                </div>
              </div>

              <div class="biz-stats">
                <div>
                  <div class="biz-stat-label">样本 / 卖家</div>
                  <div class="biz-stat-val tabular">{{ bm.item_count }} / {{ bm.seller_count }}</div>
                </div>
                <div>
                  <div class="biz-stat-label">总想要</div>
                  <div class="biz-stat-val tabular">{{ bm.want_total }}</div>
                </div>
                <div>
                  <div class="biz-stat-label">24h 增量</div>
                  <div
                    class="biz-stat-val tabular"
                    :class="{ 'text-success': bm.want_delta_24h_total > 0 }"
                  >
                    {{ bm.want_delta_24h_total > 0 ? `+${bm.want_delta_24h_total}` : '0' }}
                  </div>
                </div>
                <div>
                  <div class="biz-stat-label">中位价</div>
                  <div class="biz-stat-val tabular">
                    {{ bm.price_p50_fen !== null ? formatFenYuanText(bm.price_p50_fen) : '—' }}
                  </div>
                  <div v-if="bm.price_range_fen" class="price-band tabular">
                    {{ formatPriceRange(bm) }}
                  </div>
                </div>
              </div>

              <div v-if="bm.top_items.length" class="biz-top-section">
                <button
                  type="button"
                  class="btn btn-ghost btn-sm biz-toggle-btn"
                  :aria-expanded="Boolean(expandedBizKeys[bm.key])"
                  @click="toggleBizExpand(bm.key)"
                >
                  <ChevronDown v-if="expandedBizKeys[bm.key]" :size="14" />
                  <ChevronRight v-else :size="14" />
                  <span>代表商品示例（{{ bm.top_items.length }}）</span>
                </button>

                <ul v-if="expandedBizKeys[bm.key]" class="biz-top-list">
                  <li v-for="item in bm.top_items" :key="item.item_id" class="biz-top-item">
                    <a
                      v-if="safeExternalUrl(item.listing_url)"
                      :href="safeExternalUrl(item.listing_url)!"
                      target="_blank"
                      rel="noopener noreferrer"
                      class="biz-item-link"
                    >
                      <span>{{ item.title }}</span>
                      <ExternalLink :size="11" />
                    </a>
                    <span v-else class="biz-item-link">{{ item.title }}</span>

                    <div class="row-wrap biz-item-meta tabular" style="justify-content: space-between">
                      <div class="row-wrap">
                        <span v-if="item.price_fen !== null">{{ formatFenYuanText(item.price_fen) }}</span>
                        <span v-if="item.want_count !== null">{{ item.want_count }}人想要</span>
                        <span v-if="item.want_delta_24h && item.want_delta_24h > 0" class="text-success">
                          +{{ item.want_delta_24h }} (24h)
                        </span>
                      </div>
                      <button
                        type="button"
                        class="btn btn-ghost btn-sm"
                        @click="openRewriteFromBizItem(bm, item)"
                      >
                        <Wand2 :size="12" />
                        AI 改同款
                      </button>
                    </div>
                  </li>
                </ul>
              </div>
            </article>
          </div>
        </div>
      </section>

      <!-- Section 4: Rising & Breakout Listings -->
      <section class="panel" aria-label="增速最快与新起量黑马商品">
        <div class="panel-header">
          <div class="row-wrap">
            <TrendingUp :size="15" class="icon-primary" />
            <h2 class="panel-title">
              增速最快 &amp; 新起量黑马商品（{{ filteredRisingListings.length }} / {{ discovery.rising_listings.length }}）
            </h2>
          </div>

          <div class="row-wrap">
            <div class="tab-bar" role="group" aria-label="按信号类型筛选">
              <button
                type="button"
                class="tab-btn"
                :class="{ active: signalFilter === 'all' }"
                @click="signalFilter = 'all'"
              >
                全部
              </button>
              <button
                type="button"
                class="tab-btn"
                :class="{ active: signalFilter === '24h飙升' }"
                @click="signalFilter = '24h飙升'"
              >
                24h飙升
              </button>
              <button
                type="button"
                class="tab-btn"
                :class="{ active: signalFilter === '新起量黑马' }"
                @click="signalFilter = '新起量黑马'"
              >
                新起量黑马
              </button>
            </div>

            <select
              v-model="businessModelFilter"
              class="select"
              style="width: auto; min-width: 180px"
              aria-label="按商业模式筛选商品"
            >
              <option value="all">全部商业模式</option>
              <option v-for="opt in businessModelOptions" :key="opt.key" :value="opt.key">
                {{ opt.label }}
              </option>
            </select>
          </div>
        </div>

        <div v-if="!filteredRisingListings.length" class="panel-body">
          <p class="muted-inline" style="margin: 0">
            当前筛选条件下暂无匹配商品，可切换为「全部」查看完整榜单。
          </p>
        </div>

        <div v-else class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>闲鱼商品与标签</th>
                <th class="num-col">标价</th>
                <th class="num-col">想要数</th>
                <th class="num-col">24h 增量</th>
                <th class="num-col">浏览量</th>
                <th>最近观测</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in filteredRisingListings" :key="item.item_id">
                <td>
                  <div class="listing-cell">
                    <a
                      v-if="safeExternalUrl(item.listing_url)"
                      :href="safeExternalUrl(item.listing_url)!"
                      target="_blank"
                      rel="noopener noreferrer"
                      class="listing-title-link"
                    >
                      <span>{{ item.title }}</span>
                      <ExternalLink :size="12" class="ext-icon" />
                    </a>
                    <span v-else class="listing-title-link">{{ item.title }}</span>

                    <div class="row-wrap" style="margin-top: 4px">
                      <span class="badge" :class="signalTagClass(item.signal_tag)">
                        {{ item.signal_tag }}
                      </span>
                      <span v-if="item.business_model_label" class="badge badge-neutral">
                        {{ item.business_model_label }}
                      </span>
                      <span
                        v-for="modelName in item.detected_models"
                        :key="modelName"
                        class="badge badge-info"
                      >
                        {{ modelName }}
                      </span>
                    </div>
                  </div>
                </td>
                <td class="num-col">
                  <span v-if="item.price_fen !== null" class="tabular">
                    {{ formatFenYuanText(item.price_fen) }}
                  </span>
                  <MetricValue v-else :value="null" missing-label="缺标价" />
                </td>
                <td class="num-col">
                  <MetricValue :value="item.want_count" />
                </td>
                <td class="num-col">
                  <span
                    v-if="item.want_delta_24h !== null && item.want_delta_24h > 0"
                    class="badge badge-success tabular"
                  >
                    +{{ item.want_delta_24h }}
                    <template v-if="item.want_growth_rate !== null">
                      ({{ formatGrowthRate(item.want_growth_rate) }})
                    </template>
                  </span>
                  <span v-else-if="item.is_new_rising" class="badge badge-info">新起量</span>
                  <span v-else class="muted-inline tabular">
                    {{ item.want_delta_24h === 0 ? '0' : '—' }}
                  </span>
                </td>
                <td class="num-col">
                  <MetricValue :value="item.view_count" missing-label="—" />
                </td>
                <td class="observed-cell">
                  <span class="muted-inline tabular">{{ formatUtcDisplay(item.observed_at) }}</span>
                </td>
                <td>
                  <button
                    type="button"
                    class="btn btn-sm"
                    @click="openRewriteFromRising(item)"
                  >
                    <Wand2 :size="12" />
                    AI 改同款
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>

    <!-- Viral Rewrite AI Agent Drawer -->
    <div
      v-if="rewriteOpen"
      class="rewrite-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="爆款文案 AI Agent 改同款"
      @click.self="rewriteOpen = false"
    >
      <aside class="rewrite-drawer">
        <header class="rewrite-header">
          <div class="row-wrap">
            <Wand2 :size="17" class="icon-primary" />
            <div>
              <h2 class="panel-title" style="margin: 0">爆款文案 AI Agent 改同款</h2>
              <span class="muted-inline">先拆解爆款钩子与搜词节奏，剔除违规风险词，再按你的需要改写</span>
            </div>
          </div>
          <button
            type="button"
            class="btn btn-ghost btn-sm"
            aria-label="关闭改同款抽屉"
            @click="rewriteOpen = false"
          >
            <X :size="16" />
          </button>
        </header>

        <div class="rewrite-body stack-md">
          <div class="panel-subtle panel-body stack-sm">
            <div class="row-wrap" style="justify-content: space-between">
              <strong style="font-size: 13px">1. 参考爆款素材</strong>
              <div class="row-wrap">
                <span v-if="rewriteForm.business_model_label" class="badge badge-neutral">
                  {{ rewriteForm.business_model_label }}
                </span>
                <span v-if="rewriteForm.source_want_count !== null" class="badge badge-info">
                  {{ rewriteForm.source_want_count }} 人想要
                </span>
                <span v-if="rewriteForm.source_price_fen !== null" class="badge badge-neutral">
                  原标价 {{ formatFenYuanText(rewriteForm.source_price_fen) }}
                </span>
              </div>
            </div>

            <div>
              <label class="field-label">爆款标题 / 文案摘要</label>
              <input
                v-model="rewriteForm.source_title"
                class="input"
                placeholder="粘贴或微调要模仿的闲鱼爆款标题"
              />
            </div>

            <div>
              <label class="field-label">补充原帖正文细节（可选，粘贴越多拆解越准）</label>
              <textarea
                v-model="rewriteForm.source_description"
                rows="3"
                class="textarea"
                placeholder="如果手头有原商品详情页文案，可粘贴到这里；留空也会自动读取已采集描述"
              />
            </div>
          </div>

          <div class="panel-subtle panel-body stack-sm">
            <strong style="font-size: 13px">2. 告诉我你的改写要求</strong>
            <div>
              <label class="field-label">我的需要 / 改写目标（必填）</label>
              <textarea
                v-model="rewriteForm.user_need"
                rows="3"
                class="textarea"
                placeholder="例如：做成 Seedance 30s 提示词与实操资料包，明码标价 19.9，强调新手易上手、无隐藏二次收费"
              />
            </div>
            <div class="row-wrap">
              <button
                v-for="(preset, idx) in REWRITE_PRESETS"
                :key="idx"
                type="button"
                class="preset-chip"
                @click="rewriteForm.user_need = preset"
              >
                {{ preset }}
              </button>
            </div>

            <div class="two-col">
              <div>
                <label class="field-label">绑定我方模型（可选，自动注入交付方案与 Playbook）</label>
                <select v-model="rewriteForm.target_model_id" class="select">
                  <option value="">不绑定具体模型（通用改写）</option>
                  <option v-for="m in monitoredModels" :key="m.id" :value="m.id">
                    {{ m.name }}（{{ m.offer_complete ? '交付方案齐全' : '待补方案' }}）
                  </option>
                </select>
              </div>
              <div>
                <label class="field-label">改写风格</label>
                <select v-model="rewriteForm.style" class="select">
                  <option value="balanced">平衡转化（推荐，兼顾搜词与信任）</option>
                  <option value="hook_strong">强痛点钩子（更抓闲鱼瀑布流点击）</option>
                  <option value="professional">专业稳重（突出参数边界与交付清晰）</option>
                </select>
              </div>
            </div>

            <div v-if="rewriteError" class="banner banner-danger">
              <span>{{ rewriteError }}</span>
            </div>

            <div class="row-wrap" style="justify-content: flex-end">
              <button
                type="button"
                class="btn btn-primary"
                :disabled="rewriteBusy"
                @click="handleRunViralRewrite"
              >
                <Sparkles :size="14" />
                {{ rewriteBusy ? 'AI Agent 正在拆解改写...' : 'AI Agent 改同款文案' }}
              </button>
            </div>
          </div>

          <template v-if="rewriteResult">
            <div v-if="rewriteResult.compliance_warnings.length" class="banner banner-warning">
              <span>{{ rewriteResult.compliance_warnings.join('；') }}</span>
            </div>

            <!-- Breakdown -->
            <div class="panel panel-body stack-sm">
              <div class="row-wrap" style="justify-content: space-between">
                <strong style="font-size: 13px">爆款结构拆解</strong>
                <span class="badge badge-info">{{ rewriteResult.generator_source }}</span>
              </div>
              <div class="breakdown-grid">
                <div><strong>钩子分析：</strong>{{ rewriteResult.breakdown.hook_analysis }}</div>
                <div><strong>搜词布局：</strong>{{ rewriteResult.breakdown.keyword_layout }}</div>
                <div><strong>转化节奏：</strong>{{ rewriteResult.breakdown.conversion_structure }}</div>
              </div>
              <div v-if="rewriteResult.breakdown.risks_removed.length" class="row-wrap">
                <span class="meta-label">已剔除风险：</span>
                <span
                  v-for="(risk, idx) in rewriteResult.breakdown.risks_removed"
                  :key="idx"
                  class="badge badge-warning"
                >
                  {{ risk }}
                </span>
              </div>
            </div>

            <!-- Rewritten Copy Editor -->
            <div class="panel panel-body stack-sm">
              <div class="row-wrap" style="justify-content: space-between">
                <strong style="font-size: 13px">改写后的同款文案（可直接微调）</strong>
                <span
                  class="badge"
                  :class="editableRewrite.title.length > 30 ? 'badge-danger' : 'badge-success'"
                >
                  标题 {{ editableRewrite.title.length }}/30 字
                </span>
              </div>

              <div class="row-wrap">
                <input v-model="editableRewrite.title" class="input" style="flex: 1" />
                <button
                  type="button"
                  class="btn btn-sm"
                  @click="copyRewriteText(editableRewrite.title, '标题')"
                >
                  <Copy :size="12" />
                  复制标题
                </button>
              </div>

              <div v-if="rewriteResult.alt_titles.length" class="row-wrap">
                <span class="muted-inline">备选标题（点击替换）：</span>
                <button
                  v-for="(alt, idx) in rewriteResult.alt_titles"
                  :key="idx"
                  type="button"
                  class="keyword-chip"
                  @click="editableRewrite.title = alt"
                >
                  {{ alt }}
                </button>
              </div>

              <div>
                <label class="field-label">详情正文</label>
                <textarea v-model="editableRewrite.body" rows="8" class="textarea" />
              </div>

              <div class="two-col">
                <div>
                  <label class="field-label">核心卖点（每行一条）</label>
                  <textarea v-model="editableRewrite.selling_points_text" rows="5" class="textarea" />
                </div>
                <div>
                  <div class="row-wrap" style="justify-content: space-between; margin-bottom: 4px">
                    <label class="field-label" style="margin-bottom: 0">首图大字排版建议</label>
                    <button
                      type="button"
                      class="btn btn-ghost btn-sm"
                      @click="copyRewriteText(editableRewrite.cover_layout_notes, '首图建议')"
                    >
                      <Copy :size="12" />
                      复制
                    </button>
                  </div>
                  <textarea v-model="editableRewrite.cover_layout_notes" rows="5" class="textarea" />
                </div>
              </div>

              <div class="muted-inline">
                <strong>改写说明：</strong>{{ rewriteResult.adaptation_notes }}
              </div>

              <div v-if="savedDraftInfo" class="banner banner-info">
                <span>已保存为草稿 {{ savedDraftInfo.version_label }}</span>
                <button
                  type="button"
                  class="btn btn-sm"
                  @click="goDrafts(savedDraftInfo.model_id)"
                >
                  前往草稿箱查看
                  <ArrowRight :size="12" />
                </button>
              </div>

              <div class="row-wrap" style="justify-content: space-between; padding-top: 4px">
                <div class="row-wrap">
                  <button
                    type="button"
                    class="btn btn-sm"
                    @click="
                      copyRewriteText(`${editableRewrite.title}\n\n${editableRewrite.body}`, '完整文案')
                    "
                  >
                    <Copy :size="13" />
                    复制完整文案
                  </button>
                  <button
                    v-if="rewriteForm.target_model_id"
                    type="button"
                    class="btn btn-sm"
                    :disabled="rewritePlaybookBusy"
                    @click="handleSaveBreakdownToPlaybook"
                  >
                    <Brain :size="13" />
                    {{ rewritePlaybookBusy ? '沉淀中...' : '沉淀爆款结构到 Agent 记忆' }}
                  </button>
                </div>

                <button
                  v-if="rewriteForm.target_model_id"
                  type="button"
                  class="btn btn-primary btn-sm"
                  :disabled="rewriteSaveBusy || !editableRewrite.title.trim() || !editableRewrite.body.trim()"
                  @click="handleSaveRewrittenToDraft"
                >
                  <Save :size="13" />
                  {{ rewriteSaveBusy ? '保存中...' : '保存到模型草稿箱' }}
                </button>
                <span v-else class="muted-inline">在上方绑定一个模型后可直接存入草稿箱</span>
              </div>
            </div>
          </template>
        </div>
      </aside>
    </div>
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
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--ink-secondary);
  font-size: 12.5px;
  font-weight: 550;
  transition: background-color 140ms ease, color 140ms ease;
}

.tab-btn:hover:not(:disabled) {
  color: var(--ink);
}

.tab-btn.active {
  background: var(--bg);
  color: var(--ink);
  border-color: var(--border);
}

.pill-group {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px;
}

.pill-btn {
  padding: 3px 9px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border);
  background: var(--bg);
  color: var(--ink-secondary);
  font-size: 12px;
  font-weight: 500;
  transition: background-color 140ms ease, border-color 140ms ease, color 140ms ease;
}

.pill-btn:hover {
  background: var(--surface-hover);
  color: var(--ink);
}

.pill-btn.active {
  background: var(--primary);
  border-color: var(--primary);
  color: var(--on-primary);
}

.loading-box {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: var(--ink-secondary);
}

.empty-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 48px;
  height: 48px;
  border-radius: var(--radius-pill);
  background: var(--primary-soft);
  color: var(--primary);
  margin-bottom: var(--space-3);
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: var(--space-3);
}

.kpi-card {
  padding: var(--space-3) var(--space-4);
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.kpi-card-highlight {
  border-color: var(--accent);
  background: var(--accent-soft);
}

.kpi-label {
  font-size: 12px;
  color: var(--ink-secondary);
  font-weight: 550;
}

.kpi-value {
  font-size: 24px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--ink);
  line-height: 1.25;
}

.kpi-value-accent {
  color: var(--accent);
}

.kpi-sub {
  font-size: 11.5px;
  color: var(--muted);
}

.ai-brief-panel {
  border-color: var(--primary);
}

.ai-brief-header {
  background: var(--primary-soft);
}

.ai-headline {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--ink);
  line-height: 1.5;
}

.ai-brief-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-3);
}

.ai-brief-col {
  padding: var(--space-3);
  border-radius: var(--radius-md);
  border: 1px solid var(--border);
  background: var(--surface);
}

.ai-brief-col-risk {
  background: var(--status-warning-bg);
  border-color: var(--status-warning);
}

.ai-col-title {
  margin: 0 0 8px;
  font-size: 12.5px;
  font-weight: 650;
  color: var(--ink);
  display: flex;
  align-items: center;
  gap: 5px;
}

.ai-col-title-risk {
  color: var(--status-warning);
}

.ai-list {
  margin: 0;
  padding-left: 16px;
  font-size: 12.5px;
  color: var(--ink-secondary);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.ai-keywords-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  padding-top: var(--space-2);
  border-top: 1px solid var(--border);
}

.keyword-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border-strong);
  background: var(--bg);
  color: var(--ink);
  font-size: 12px;
  transition: background-color 140ms ease, border-color 140ms ease;
}

.keyword-chip:hover {
  background: var(--primary-soft);
  border-color: var(--primary);
}

.chip-meta {
  font-size: 11px;
  color: var(--muted);
}

.decision-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-4);
  align-items: start;
}

.decision-card {
  padding: var(--space-3);
  border-radius: var(--radius-md);
  border: 1px solid var(--border);
  background: var(--surface);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.decision-card-top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.decision-name {
  font-size: 14px;
  color: var(--ink);
}

.metric-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.metric-pill {
  font-size: 12px;
  color: var(--ink-secondary);
  padding: 2px 8px;
  border-radius: var(--radius-sm);
  background: var(--bg);
  border: 1px solid var(--border);
}

.metric-pill-positive {
  background: var(--status-success-bg);
  border-color: var(--status-success-bg);
  color: var(--status-success);
}

.decision-reason {
  margin: 0;
  font-size: 12.5px;
  color: var(--ink-secondary);
  line-height: 1.5;
}

.entry-tip {
  padding: 7px 10px;
  border-radius: var(--radius-sm);
  background: var(--primary-soft);
  color: var(--ink);
  font-size: 12.5px;
  line-height: 1.45;
}

.example-list {
  font-size: 12px;
  color: var(--muted);
}

.example-list ul {
  margin: 4px 0 0;
  padding-left: 16px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.emerging-strip {
  padding: var(--space-3) var(--space-4);
}

.new-count-tag {
  margin-left: 4px;
  font-size: 11px;
  font-weight: 600;
  color: var(--status-info);
}

.price-band {
  font-size: 11.5px;
  color: var(--muted);
}

.score-main {
  font-weight: 650;
  color: var(--ink);
}

.biz-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-3);
}

.biz-card {
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-md);
  border: 1px solid var(--border);
  background: var(--surface);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.biz-card-danger {
  border-color: var(--status-danger);
  background: var(--status-danger-bg);
}

.biz-card-muted {
  opacity: 0.78;
}

.biz-card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-2);
}

.biz-title {
  font-size: 13.5px;
  color: var(--ink);
  line-height: 1.35;
}

.biz-desc {
  margin: 0;
  font-size: 12.5px;
  color: var(--ink-secondary);
  line-height: 1.45;
}

.biz-risk-note {
  font-size: 12px;
  color: var(--ink-secondary);
  padding: 6px 8px;
  border-radius: var(--radius-sm);
  background: var(--bg);
  border: 1px solid var(--border);
}

.biz-risk-note.is-high {
  color: var(--status-danger);
  border-color: var(--status-danger);
  font-weight: 550;
}

.share-block {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.share-label-row {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
}

.share-track {
  height: 6px;
  border-radius: var(--radius-pill);
  background: var(--border);
  overflow: hidden;
}

.share-fill {
  height: 100%;
  border-radius: var(--radius-pill);
  background: var(--primary);
}

.share-fill-danger {
  background: var(--status-danger);
}

.biz-stats {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 6px;
  padding-top: 6px;
  border-top: 1px solid var(--border);
}

.biz-stat-label {
  font-size: 11px;
  color: var(--muted);
}

.biz-stat-val {
  font-size: 13px;
  font-weight: 650;
  color: var(--ink);
}

.biz-top-section {
  padding-top: 6px;
  border-top: 1px solid var(--border);
}

.biz-toggle-btn {
  padding-left: 4px;
  padding-right: 8px;
}

.biz-top-list {
  list-style: none;
  margin: 6px 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.biz-top-item {
  padding: 6px 8px;
  border-radius: var(--radius-sm);
  background: var(--bg);
  border: 1px solid var(--border);
  font-size: 12px;
}

.biz-item-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-weight: 500;
  line-height: 1.4;
}

.biz-item-meta {
  margin-top: 3px;
  font-size: 11.5px;
  color: var(--muted);
}

.listing-cell {
  max-width: 520px;
}

.listing-title-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-weight: 550;
  color: var(--ink);
  line-height: 1.4;
}

.listing-title-link:hover {
  color: var(--primary);
}

.ext-icon {
  flex-shrink: 0;
  color: var(--muted);
}

.observed-cell {
  white-space: nowrap;
}

.muted-inline {
  font-size: 12px;
  color: var(--muted);
}

.meta-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-secondary);
}

.text-success {
  color: var(--status-success);
}

.icon-primary {
  color: var(--primary);
}

.icon-accent {
  color: var(--accent);
}

.spin {
  animation: spin 0.9s linear infinite;
}

@keyframes spin {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 1160px) {
  .kpi-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }

  .biz-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 980px) {
  .decision-grid,
  .ai-brief-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 720px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .biz-grid {
    grid-template-columns: 1fr;
  }

  .biz-stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.rewrite-backdrop {
  position: fixed;
  inset: 0;
  z-index: 60;
  background: rgba(15, 23, 42, 0.45);
  display: flex;
  justify-content: flex-end;
}

.rewrite-drawer {
  width: min(760px, 100vw);
  height: 100vh;
  background: var(--bg);
  border-left: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  box-shadow: -8px 0 32px rgba(15, 23, 42, 0.16);
}

.rewrite-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-4);
  border-bottom: 1px solid var(--border);
  background: var(--surface);
}

.rewrite-body {
  flex: 1;
  overflow-y: auto;
  padding: var(--space-4);
}

.two-col {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-3);
}

.preset-chip {
  font-size: 11.5px;
  padding: 4px 10px;
  border-radius: var(--radius-pill);
  border: 1px solid var(--border);
  background: var(--bg);
  color: var(--ink-secondary);
  text-align: left;
  cursor: pointer;
}

.preset-chip:hover {
  border-color: var(--primary);
  background: var(--primary-soft);
  color: var(--ink);
}

.breakdown-grid {
  display: grid;
  gap: 6px;
  font-size: 12.5px;
  color: var(--ink-secondary);
}

@media (max-width: 720px) {
  .two-col {
    grid-template-columns: 1fr;
  }
}
</style>

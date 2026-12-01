<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import {
  AlertTriangle,
  Brain,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Compass,
  Copy,
  ExternalLink,
  History,
  Link2,
  Plus,
  RefreshCw,
  Save,
  Settings,
  Sparkles,
  Trash2,
  TrendingUp,
} from 'lucide-vue-next';
import { ApiError, api, pollJobV1 } from '@/api/client';
import { useToast } from '@/composables/useToast';
import {
  formatApiError,
  formatFenYuanText,
  formatUtcDisplay,
  getMissingOfferLabels,
  jobStatusMeta,
  toLocalDateInput,
  toLocalDateTimeInput,
} from '@/utils/format';
import type {
  AiSettings,
  CaptureRunV1,
  DailyResultV1,
  DailyResultsV1,
  DraftDetailV1,
  DraftRevisionV1,
  DraftSummaryV1,
  ModelOfferResponseV1,
  ModelV1,
  PlaybookRuleType,
  PlaybookRuleV1,
  PublicationV1,
  StrategyRecommendationV1,
  TrafficComparisonV1,
  TrafficDirectionV1,
  V1Job,
} from '@/types/api';
import MetricValue from '@/components/MetricValue.vue';

const route = useRoute();
const router = useRouter();
const { push } = useToast();

const models = ref<ModelV1[]>([]);
const selectedModelId = ref<string | null>(null);
const offerMeta = ref<ModelOfferResponseV1 | null>(null);
const drafts = ref<DraftSummaryV1[]>([]);
const currentDraftDetail = ref<DraftDetailV1 | null>(null);
const viewingRevision = ref<DraftRevisionV1 | null>(null);
const marketEvidenceRuns = ref<CaptureRunV1[]>([]);
const selectedEvidenceRunId = ref('');
const angleHint = ref('');
const draftJob = ref<V1Job<{ draft_id?: string; revision_id?: string }> | null>(null);
const busyDraft = ref(false);
const busySaveRevision = ref(false);
const revisionConflict = ref(false);

const strategyRec = ref<StrategyRecommendationV1 | null>(null);
const busyStrategy = ref(false);
const busyEvolve = ref(false);
const showCompetitorSamples = ref(false);
const playbookRules = ref<PlaybookRuleV1[]>([]);
const newRuleForm = reactive<{ rule_type: PlaybookRuleType; content: string }>({
  rule_type: 'traffic_angle',
  content: '',
});

const RULE_TYPE_LABELS: Record<PlaybookRuleType, string> = {
  keyword: '核心热词',
  title_formula: '标题公式',
  traffic_angle: '流量方向',
  winning_pattern: '测款胜出',
  avoid: '避坑规则',
};

const PLAYBOOK_SOURCE_LABELS: Record<PlaybookRuleV1['source'], string> = {
  manual: '手动沉淀',
  ai_evolved: 'AI 提炼',
  trial_feedback: '测款进化',
};

const aiSettings = ref<AiSettings | null>(null);
const showAiSettings = ref(false);
const aiForm = reactive({
  base_url: '',
  api_key: '',
  model_name: 'deepseek-chat',
  temperature: 0.6,
});

const draftForm = reactive({
  title: '',
  description: '',
  selling_points_text: '',
});

const publications = ref<PublicationV1[]>([]);
const selectedCompareIds = ref<string[]>([]);
const comparisonByPubId = ref<Record<string, TrafficComparisonV1>>({});
const expandedPubId = ref<string | null>(null);
const dailyResultsByPubId = ref<Record<string, DailyResultsV1>>({});
const loadingDailyPubId = ref<string | null>(null);

const bindForm = reactive({
  draft_revision_id: '',
  listing_url: '',
  published_at_local: toLocalDateTimeInput(),
});

const metricForm = reactive({
  publication_id: '',
  record_date: toLocalDateInput(),
  views: '',
  wants: '',
  new_qualified_buyers: '',
});

const selectedModel = computed(
  () => models.value.find((m) => m.id === selectedModelId.value) ?? null
);

const isModelReadyToGenerate = computed(() =>
  Boolean(
    selectedModel.value &&
      selectedModel.value.integration_status === 'connected' &&
      offerMeta.value?.offer_complete &&
      offerMeta.value?.offer_revision_id
  )
);

const readinessMissingItems = computed(() => {
  const missing: string[] = [];
  if (selectedModel.value && selectedModel.value.integration_status !== 'connected') {
    missing.push('我方尚未接入该模型');
  }
  missing.push(...getMissingOfferLabels(offerMeta.value?.offer ?? null));
  return missing;
});

const activeDisplayedRevision = computed<DraftRevisionV1 | null>(
  () => viewingRevision.value ?? currentDraftDetail.value
);

const isViewingHistorical = computed(() =>
  Boolean(
    viewingRevision.value &&
      currentDraftDetail.value &&
      viewingRevision.value.revision_id !== currentDraftDetail.value.latest_revision_id
  )
);

const draftRevisionOptions = computed(() => {
  const options: Array<{ revision_id: string; label: string }> = [];
  const seen = new Set<string>();

  if (currentDraftDetail.value) {
    currentDraftDetail.value.revisions.forEach((rev, idx) => {
      if (seen.has(rev.revision_id)) return;
      seen.add(rev.revision_id);
      const isLatest = rev.revision_id === currentDraftDetail.value?.latest_revision_id;
      options.push({
        revision_id: rev.revision_id,
        label: `${currentDraftDetail.value?.version_label} · Rev #${idx + 1}${isLatest ? '（最新）' : ''} · ${rev.title.slice(0, 14)}`,
      });
    });
  }

  for (const d of drafts.value) {
    if (seen.has(d.latest_revision_id)) continue;
    seen.add(d.latest_revision_id);
    options.push({
      revision_id: d.latest_revision_id,
      label: `${d.version_label} · 最新 (${d.latest_revision_id.slice(0, 8)}) · ${d.title.slice(0, 14)}`,
    });
  }
  return options;
});

const selectedMetricPublication = computed(
  () => publications.value.find((p) => p.id === metricForm.publication_id) ?? null
);

const comparisonRows = computed(() => {
  const rows = publications.value.map((pub) => ({
    publication: pub,
    selected: selectedCompareIds.value.includes(pub.id),
    metrics: comparisonByPubId.value[pub.id] ?? null,
  }));

  rows.sort((a, b) => {
    const aSel = a.selected ? 0 : 1;
    const bSel = b.selected ? 0 : 1;
    if (aSel !== bSel) return aSel - bSel;

    const aInq = a.metrics?.qualified_inquiries ?? null;
    const bInq = b.metrics?.qualified_inquiries ?? null;
    if ((aInq === null) !== (bInq === null)) return aInq === null ? 1 : -1;
    if (aInq !== null && bInq !== null && aInq !== bInq) return bInq - aInq;

    const aWants = a.metrics?.latest_wants ?? null;
    const bWants = b.metrics?.latest_wants ?? null;
    if ((aWants === null) !== (bWants === null)) return aWants === null ? 1 : -1;
    if (aWants !== null && bWants !== null && aWants !== bWants) return bWants - aWants;

    return b.publication.published_date.localeCompare(a.publication.published_date);
  });
  return rows;
});

function syncDraftForm(rev: DraftRevisionV1 | null) {
  if (!rev) {
    draftForm.title = '';
    draftForm.description = '';
    draftForm.selling_points_text = '';
    return;
  }
  draftForm.title = rev.title;
  draftForm.description = rev.description;
  draftForm.selling_points_text = rev.selling_points.join('\n');
}

async function selectDraft(draftId: string) {
  try {
    const detail = await api.getDraftDetailV1(draftId);
    currentDraftDetail.value = detail;
    viewingRevision.value = null;
    revisionConflict.value = false;
    syncDraftForm(detail);
    bindForm.draft_revision_id = detail.latest_revision_id;
  } catch (err) {
    push(formatApiError(err, '读取草稿详情失败'), 'error');
  }
}

async function selectRevision(revisionId: string) {
  if (!currentDraftDetail.value) return;
  if (revisionId === currentDraftDetail.value.latest_revision_id) {
    viewingRevision.value = null;
    syncDraftForm(currentDraftDetail.value);
    bindForm.draft_revision_id = currentDraftDetail.value.latest_revision_id;
    return;
  }
  try {
    const rev = await api.getDraftRevisionV1(currentDraftDetail.value.draft_id, revisionId);
    viewingRevision.value = rev;
    syncDraftForm(rev);
    bindForm.draft_revision_id = rev.revision_id;
  } catch (err) {
    push(formatApiError(err, '读取历史修订失败'), 'error');
  }
}

async function loadModelWorkspace(modelId: string) {
  revisionConflict.value = false;
  draftJob.value = null;
  strategyRec.value = null;
  showCompetitorSamples.value = false;
  try {
    const [offerRes, draftsRes, marketRunsRes, quickStrategy] = await Promise.all([
      api.getModelOfferV1(modelId),
      api.getModelDraftsV1(modelId),
      api.getCaptureRunsV1('market'),
      api.recommendDraftStrategyV1(modelId, { use_ai: false }).catch(() => null),
    ]);
    if (selectedModelId.value !== modelId) return;
    offerMeta.value = offerRes;
    drafts.value = draftsRes.items;
    marketEvidenceRuns.value = marketRunsRes.items.filter((r) => r.status === 'succeeded');
    strategyRec.value = quickStrategy;
    playbookRules.value = quickStrategy?.playbook_rules ?? [];

    if (
      quickStrategy?.evidence_run_id &&
      marketEvidenceRuns.value.some((r) => r.id === quickStrategy.evidence_run_id)
    ) {
      selectedEvidenceRunId.value = quickStrategy.evidence_run_id;
    } else if (
      selectedEvidenceRunId.value &&
      !marketEvidenceRuns.value.some((r) => r.id === selectedEvidenceRunId.value)
    ) {
      selectedEvidenceRunId.value = '';
    }

    if (draftsRes.items.length > 0) {
      await selectDraft(draftsRes.items[0].draft_id);
    } else {
      currentDraftDetail.value = null;
      viewingRevision.value = null;
      syncDraftForm(null);
      bindForm.draft_revision_id = '';
    }
  } catch (err) {
    push(formatApiError(err, '加载模型草稿工作区失败'), 'error');
  }
}

async function handleRecommendStrategy(useAi = true) {
  if (!selectedModel.value) return;
  busyStrategy.value = true;
  try {
    const res = await api.recommendDraftStrategyV1(selectedModel.value.id, {
      evidence_run_id: selectedEvidenceRunId.value || null,
      use_ai: useAi,
    });
    strategyRec.value = res;
    playbookRules.value = res.playbook_rules;
    if (res.evidence_run_id && marketEvidenceRuns.value.some((r) => r.id === res.evidence_run_id)) {
      selectedEvidenceRunId.value = res.evidence_run_id;
    }
    push(
      res.generator_source.startsWith('openai:')
        ? `AI 策略顾问（${res.generator_source}）已基于 ${res.sample_count} 条同行样本生成推荐`
        : `已基于 ${res.sample_count} 条同行样本更新流量方向推荐`,
      'success'
    );
  } catch (err) {
    push(formatApiError(err, '生成流量方向推荐失败'), 'error');
  } finally {
    busyStrategy.value = false;
  }
}

async function handleEvolvePlaybook() {
  if (!selectedModel.value) return;
  busyEvolve.value = true;
  try {
    const res = await api.evolveModelPlaybookV1(selectedModel.value.id, {
      evidence_run_id: selectedEvidenceRunId.value || null,
      use_ai: true,
    });
    playbookRules.value = res.rules;
    if (strategyRec.value) {
      strategyRec.value = { ...strategyRec.value, playbook_rules: res.rules };
    }
    push(
      res.added_rules.length
        ? `Agent 已提炼并沉淀 ${res.added_rules.length} 条新进化规则`
        : '当前同行与测款规律已在记忆库中，暂无重复规则新增',
      'success'
    );
  } catch (err) {
    push(formatApiError(err, '进化 Agent 记忆失败'), 'error');
  } finally {
    busyEvolve.value = false;
  }
}

async function handleAddPlaybookRule() {
  if (!selectedModel.value || !newRuleForm.content.trim()) return;
  try {
    const created = await api.addPlaybookRuleV1(selectedModel.value.id, {
      rule_type: newRuleForm.rule_type,
      content: newRuleForm.content.trim(),
    });
    playbookRules.value = [created, ...playbookRules.value];
    if (strategyRec.value) {
      strategyRec.value = { ...strategyRec.value, playbook_rules: playbookRules.value };
    }
    newRuleForm.content = '';
    push('已沉淀到 Agent 进化记忆，下次写稿自动生效', 'success');
  } catch (err) {
    push(formatApiError(err, '保存规则失败'), 'error');
  }
}

async function handleDeletePlaybookRule(ruleId: string) {
  if (!selectedModel.value) return;
  try {
    await api.deletePlaybookRuleV1(selectedModel.value.id, ruleId);
    playbookRules.value = playbookRules.value.filter((r) => r.id !== ruleId);
    if (strategyRec.value) {
      strategyRec.value = { ...strategyRec.value, playbook_rules: playbookRules.value };
    }
    push('已移除该条进化规则', 'success');
  } catch (err) {
    push(formatApiError(err, '删除规则失败'), 'error');
  }
}

function appendKeywordToAngle(term: string) {
  const current = angleHint.value.trim();
  if (current.includes(term)) return;
  angleHint.value = current ? `${current} ${term}` : term;
}

async function handleGenerateFromDirection(dir: TrafficDirectionV1) {
  const kwHint = dir.recommended_keywords.slice(0, 3).join('/');
  angleHint.value = kwHint ? `${dir.angle}（热词：${kwHint}）` : dir.angle;
  if (
    strategyRec.value?.evidence_run_id &&
    marketEvidenceRuns.value.some((r) => r.id === strategyRec.value?.evidence_run_id)
  ) {
    selectedEvidenceRunId.value = strategyRec.value.evidence_run_id;
  }
  if (!isModelReadyToGenerate.value) {
    push('已将推荐方向填入角度框；请先补齐交付方案后再生成草稿', 'info');
    return;
  }
  await handleGenerateDraft();
}

async function loadTrafficComparison() {
  if (!selectedCompareIds.value.length) {
    comparisonByPubId.value = {};
    return;
  }
  try {
    const res = await api.getTrafficComparisonV1(selectedCompareIds.value);
    comparisonByPubId.value = Object.fromEntries(res.items.map((item) => [item.publication_id, item]));
  } catch (err) {
    push(formatApiError(err, '加载 7 天测款对比失败'), 'error');
  }
}

async function loadPublicationsAndComparison(preferredSelectId?: string) {
  const res = await api.getPublicationsV1();
  publications.value = res.items;

  const validIds = new Set(res.items.map((p) => p.id));
  const kept = selectedCompareIds.value.filter((id) => validIds.has(id));
  if (!kept.length && res.items.length) {
    selectedCompareIds.value = res.items.map((p) => p.id);
  } else if (preferredSelectId && validIds.has(preferredSelectId) && !kept.includes(preferredSelectId)) {
    selectedCompareIds.value = [...kept, preferredSelectId];
  } else {
    selectedCompareIds.value = kept;
  }

  if (preferredSelectId && validIds.has(preferredSelectId)) {
    metricForm.publication_id = preferredSelectId;
  } else if (!metricForm.publication_id || !validIds.has(metricForm.publication_id)) {
    metricForm.publication_id = res.items[0]?.id ?? '';
  }

  await loadTrafficComparison();
}

watch(selectedModelId, (id) => {
  if (id !== null) {
    void loadModelWorkspace(id);
  }
});

onMounted(async () => {
  try {
    const [modelsRes, aiCfg] = await Promise.all([
      api.getModelsV1(),
      api.getAiSettings(),
    ]);
    models.value = modelsRes.items;
    aiSettings.value = aiCfg;
    aiForm.base_url = aiCfg.base_url;
    aiForm.model_name = aiCfg.model_name;
    aiForm.temperature = aiCfg.temperature;

    await loadPublicationsAndComparison();

    const qModelId = typeof route.query.modelId === 'string' ? route.query.modelId : '';
    if (qModelId && modelsRes.items.some((m) => m.id === qModelId)) {
      selectedModelId.value = qModelId;
    } else if (modelsRes.items.length > 0) {
      const firstReady =
        modelsRes.items.find(
          (m) => m.integration_status === 'connected' && m.offer_complete
        ) ?? modelsRes.items[0];
      selectedModelId.value = firstReady.id;
    }
  } catch (err) {
    push(formatApiError(err, '初始化草稿与测款页面失败'), 'error');
  }
});

async function handleSaveAiSettings() {
  try {
    aiSettings.value = await api.updateAiSettings({
      base_url: aiForm.base_url,
      api_key: aiForm.api_key ? aiForm.api_key : undefined,
      model_name: aiForm.model_name,
      temperature: aiForm.temperature,
    });
    aiForm.api_key = '';
    push('AI 模型配置已保存', 'success');
    showAiSettings.value = false;
  } catch (err) {
    push(formatApiError(err, '保存 AI 配置失败'), 'error');
  }
}

async function handleGenerateDraft() {
  if (!selectedModel.value || !offerMeta.value?.offer_revision_id) return;
  busyDraft.value = true;
  revisionConflict.value = false;
  try {
    const { job_id } = await api.generateDraftV1(selectedModel.value.id, {
      offer_revision_id: offerMeta.value.offer_revision_id,
      evidence_run_id: selectedEvidenceRunId.value || null,
      angle: angleHint.value.trim(),
    });
    draftJob.value = { id: job_id, kind: 'generate_draft', status: 'queued', result: null, error: null };

    const finished = await pollJobV1<{ draft_id?: string; revision_id?: string }>(job_id, {
      timeoutMs: 45000,
      onUpdate: (job) => {
        draftJob.value = job;
      },
    });
    if (finished.status === 'failed') {
      push(finished.error?.message || '生成草稿失败', 'error');
      return;
    }

    angleHint.value = '';
    const draftsRes = await api.getModelDraftsV1(selectedModel.value.id);
    drafts.value = draftsRes.items;
    const generatedDraftId = finished.result?.draft_id ?? draftsRes.items[0]?.draft_id;
    if (generatedDraftId) {
      await selectDraft(generatedDraftId);
    }
    push('已生成新草稿', 'success');
  } catch (err) {
    push(formatApiError(err, '生成草稿失败'), 'error');
  } finally {
    busyDraft.value = false;
  }
}

async function handleSaveRevision() {
  if (!currentDraftDetail.value || !selectedModel.value || isViewingHistorical.value) return;
  const sellingPoints = draftForm.selling_points_text
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean);

  busySaveRevision.value = true;
  revisionConflict.value = false;
  try {
    await api.saveDraftRevisionV1(currentDraftDetail.value.draft_id, {
      base_revision_id: currentDraftDetail.value.latest_revision_id,
      title: draftForm.title.trim(),
      description: draftForm.description.trim(),
      selling_points: sellingPoints,
    });
    const draftsRes = await api.getModelDraftsV1(selectedModel.value.id);
    drafts.value = draftsRes.items;
    await selectDraft(currentDraftDetail.value.draft_id);
    push('已保存为新草稿修订', 'success');
  } catch (err) {
    if (err instanceof ApiError && err.code === 'draft_revision_conflict') {
      revisionConflict.value = true;
    }
    push(formatApiError(err, '保存草稿修订失败'), 'error');
  } finally {
    busySaveRevision.value = false;
  }
}

async function copyText(text: string, label: string) {
  try {
    await navigator.clipboard.writeText(text);
    push(`已复制${label}`, 'success');
  } catch {
    push('浏览器剪贴板受限，请手动框选复制', 'error');
  }
}

async function handleBindPublication() {
  if (!bindForm.draft_revision_id) {
    push('请先选择要绑定的草稿修订版本', 'error');
    return;
  }
  const parsedTime = new Date(bindForm.published_at_local);
  if (!bindForm.published_at_local || Number.isNaN(parsedTime.getTime())) {
    push('请填写有效的上架时间', 'error');
    return;
  }
  try {
    const created = await api.createPublicationV1({
      draft_revision_id: bindForm.draft_revision_id,
      listing_url: bindForm.listing_url.trim(),
      published_at: parsedTime.toISOString(),
    });
    bindForm.listing_url = '';
    await loadPublicationsAndComparison(created.id);
    push('已登记线上闲鱼商品链接', 'success');
  } catch (err) {
    push(formatApiError(err, '登记上架链接失败'), 'error');
  }
}

function parseOptionalCount(raw: string | number): number | null {
  const trimmed = String(raw ?? '').trim();
  if (trimmed === '') return null;
  const parsed = Number(trimmed);
  if (!Number.isInteger(parsed) || parsed < 0) {
    throw new Error('浏览、想要和有效咨询必须是非负整数，或留空表示未记录');
  }
  return parsed;
}

async function handleSaveDailyResult() {
  if (!metricForm.publication_id) {
    push('请先选择或登记一条已上架商品链接', 'error');
    return;
  }
  try {
    await api.upsertPublicationDailyResultV1(metricForm.publication_id, metricForm.record_date, {
      views: parseOptionalCount(metricForm.views),
      wants: parseOptionalCount(metricForm.wants),
      new_qualified_buyers: parseOptionalCount(metricForm.new_qualified_buyers),
    });
    dailyResultsByPubId.value[metricForm.publication_id] =
      await api.getPublicationDailyResultsV1(metricForm.publication_id);
    if (!selectedCompareIds.value.includes(metricForm.publication_id)) {
      selectedCompareIds.value = [...selectedCompareIds.value, metricForm.publication_id];
    }
    await loadTrafficComparison();
    push(`已保存 ${metricForm.record_date} 测款数据`, 'success');
  } catch (err) {
    push(formatApiError(err, '保存测款数据失败'), 'error');
  }
}

async function toggleCompareSelection(pubId: string) {
  if (selectedCompareIds.value.includes(pubId)) {
    selectedCompareIds.value = selectedCompareIds.value.filter((id) => id !== pubId);
  } else {
    selectedCompareIds.value = [...selectedCompareIds.value, pubId];
  }
  await loadTrafficComparison();
}

async function selectAllCompare() {
  selectedCompareIds.value = publications.value.map((p) => p.id);
  await loadTrafficComparison();
}

async function selectModelCompareOnly() {
  if (!selectedModel.value) return;
  const matching = publications.value
    .filter((p) => p.model_id === selectedModel.value?.id)
    .map((p) => p.id);
  selectedCompareIds.value = matching;
  await loadTrafficComparison();
}

async function toggleDailyBreakdown(pubId: string) {
  if (expandedPubId.value === pubId) {
    expandedPubId.value = null;
    return;
  }
  expandedPubId.value = pubId;
  loadingDailyPubId.value = pubId;
  try {
    dailyResultsByPubId.value[pubId] = await api.getPublicationDailyResultsV1(pubId);
  } catch (err) {
    push(formatApiError(err, '读取每日明细失败'), 'error');
  } finally {
    loadingDailyPubId.value = null;
  }
}

function prefillDailyEntry(pubId: string, item: DailyResultV1) {
  metricForm.publication_id = pubId;
  metricForm.record_date = item.date;
  metricForm.views = item.views === null ? '' : String(item.views);
  metricForm.wants = item.wants === null ? '' : String(item.wants);
  metricForm.new_qualified_buyers =
    item.new_qualified_buyers === null ? '' : String(item.new_qualified_buyers);
}
</script>

<template>
  <div class="stack-md">
    <header class="page-header">
      <div>
        <h1 class="page-title">草稿与测款</h1>
        <p class="page-subtitle">
          基于已接入模型与已确认交付方案生成不可变修订草稿；手动上架后登记闲鱼链接与草稿修订，按上架前 7 个自然日比较有效咨询。
        </p>
      </div>
      <button type="button" class="btn" @click="showAiSettings = !showAiSettings">
        <Settings :size="14" />
        AI 接口设置（{{ aiSettings?.api_key_configured ? '已配置在线模型' : '当前使用离线模板' }}）
      </button>
    </header>

    <!-- Collapsible OpenAI-compatible AI Settings -->
    <form v-if="showAiSettings" class="panel panel-body stack-sm" @submit.prevent="handleSaveAiSettings">
      <div class="row-wrap" style="justify-content: space-between">
        <strong>OpenAI 兼容接口配置（留空 API Key 则使用本地合规模板生成）</strong>
        <span v-if="aiSettings?.api_key_configured" class="badge badge-success">
          当前 Key：{{ aiSettings.api_key_masked }}
        </span>
      </div>
      <div class="three-col">
        <div>
          <label class="field-label">Base URL</label>
          <input v-model="aiForm.base_url" class="input" placeholder="https://api.deepseek.com/v1" />
        </div>
        <div>
          <label class="field-label">API Key（不改可留空）</label>
          <input v-model="aiForm.api_key" type="password" class="input" placeholder="sk-..." />
        </div>
        <div>
          <label class="field-label">模型名称</label>
          <input v-model="aiForm.model_name" class="input" placeholder="deepseek-chat" />
        </div>
      </div>
      <div class="row-wrap">
        <button type="submit" class="btn btn-primary btn-sm">保存 AI 配置</button>
        <button type="button" class="btn btn-ghost btn-sm" @click="showAiSettings = false">收起</button>
      </div>
    </form>

    <div v-if="!models.length" class="empty-state">
      <h3>尚无监控模型</h3>
      <p>请先在「模型与采集设置」创建模型，或去「机会榜」一键初始化离线演示数据。</p>
      <button type="button" class="btn btn-primary" @click="router.push('/')">前往机会榜</button>
    </div>

    <template v-else>
      <div class="draft-workspace">
        <!-- Left Model Selector -->
        <aside class="panel model-rail">
          <div class="panel-header">
            <h2 class="panel-title">选择模型</h2>
          </div>
          <div class="rail-list">
            <button
              v-for="m in models"
              :key="m.id"
              type="button"
              class="rail-item"
              :class="{ active: m.id === selectedModelId }"
              @click="selectedModelId = m.id"
            >
              <div class="rail-name">{{ m.name }}</div>
              <div class="row-wrap" style="margin-top: 4px">
                <span
                  class="badge"
                  :class="
                    m.integration_status === 'connected' && m.offer_complete
                      ? 'badge-success'
                      : m.integration_status === 'connected'
                        ? 'badge-warning'
                        : 'badge-neutral'
                  "
                >
                  {{
                    m.integration_status === 'connected' && m.offer_complete
                      ? '可生成草稿'
                      : m.integration_status === 'connected'
                        ? '待补交付方案'
                        : '未接入观察中'
                  }}
                </span>
              </div>
            </button>
          </div>
        </aside>

        <!-- Right Draft Generator & Revision Editor -->
        <section v-if="selectedModel" class="stack-md">
          <!-- Readiness Gate Banner -->
          <div
            class="banner"
            :class="isModelReadyToGenerate ? 'banner-info' : 'banner-warning'"
          >
            <div class="row-wrap">
              <CheckCircle2 v-if="isModelReadyToGenerate" :size="16" />
              <AlertTriangle v-else :size="16" />
              <template v-if="isModelReadyToGenerate">
                <span>
                  <strong>{{ selectedModel.name }}</strong> 已接入且交付方案齐全（版本
                  <span class="mono">{{ offerMeta?.offer_revision_id?.slice(0, 8) }}</span>），可生成合规草稿。
                </span>
              </template>
              <template v-else>
                <span>
                  <strong>{{ selectedModel.name }} 暂不可生成草稿：</strong>缺少
                  {{ readinessMissingItems.join('、') }}
                </span>
              </template>
            </div>
            <button
              type="button"
              class="btn btn-sm"
              @click="router.push({ path: '/models', query: { tab: 'models', editModelId: selectedModel.id } })"
            >
              去配置 / 补齐交付方案
            </button>
          </div>

          <!-- Confirmed Offer Facts Summary -->
          <div class="panel panel-body stack-sm">
            <div class="row-wrap" style="justify-content: space-between">
              <strong style="font-size: 13px">我方已确认交付方案（草稿事实基线）</strong>
              <span class="muted-text">
                生成详情的售价、功能、交付、限制和售后严格读取此处已保存版本
              </span>
            </div>
            <div v-if="offerMeta?.offer" class="confirmed-grid">
              <div>
                <span class="muted-text">支持功能：</span>
                {{ offerMeta.offer.capabilities.join('、') || '未填' }}
              </div>
              <div>
                <span class="muted-text">售价：</span>
                {{
                  offerMeta.offer.price_fen !== null
                    ? formatFenYuanText(offerMeta.offer.price_fen)
                    : '未填'
                }}
              </div>
              <div><span class="muted-text">计费单位：</span>{{ offerMeta.offer.billing_unit || '未填' }}</div>
              <div><span class="muted-text">交付方式：</span>{{ offerMeta.offer.delivery_method || '未填' }}</div>
              <div><span class="muted-text">使用限制：</span>{{ offerMeta.offer.usage_limits || '未填' }}</div>
              <div><span class="muted-text">售后约定：</span>{{ offerMeta.offer.after_sales || '未填' }}</div>
              <div>
                <span class="muted-text">发布条件：</span>
                {{ offerMeta.offer.publication_requirements_confirmed ? '已确认' : '未确认' }}
              </div>
            </div>
            <div v-else class="muted-text">尚未填写该模型的交付方案。</div>
          </div>

          <!-- Xianyu Traffic Strategy Advisor & Self-Evolving Agent Playbook -->
          <div class="panel panel-body stack-md">
            <div class="row-wrap" style="justify-content: space-between">
              <div class="row-wrap">
                <Compass :size="16" style="color: var(--primary)" />
                <strong style="font-size: 13.5px">闲鱼流量方向与写稿 Agent 推荐</strong>
                <span v-if="strategyRec?.evidence_run_id" class="badge badge-info">
                  市场批次 #{{ strategyRec.evidence_run_id }}（{{ strategyRec.sample_count }} 条同行样本）
                </span>
                <span v-else class="badge badge-neutral">尚无该模型市场样本</span>
                <span v-if="strategyRec" class="badge badge-neutral">
                  {{ strategyRec.generator_source }}
                </span>
              </div>
              <div class="row-wrap">
                <button
                  type="button"
                  class="btn btn-sm"
                  :disabled="busyEvolve"
                  @click="handleEvolvePlaybook"
                >
                  <Brain :size="13" />
                  {{ busyEvolve ? '提炼进化中...' : '从同行与测款进化 Agent' }}
                </button>
                <button
                  type="button"
                  class="btn btn-primary btn-sm"
                  :disabled="busyStrategy"
                  @click="handleRecommendStrategy(true)"
                >
                  <TrendingUp :size="13" />
                  {{ busyStrategy ? 'AI 分析中...' : 'AI 推荐流量与写稿方向' }}
                </button>
              </div>
            </div>

            <template v-if="strategyRec">
              <!-- Price Positioning & Hot Keywords Radar -->
              <div class="panel-subtle panel-body stack-sm">
                <div style="font-size: 12.5px">
                  <strong>同行定位判断：</strong>{{ strategyRec.price_positioning }}
                </div>

                <div v-if="strategyRec.hot_keywords.length" class="stack-sm">
                  <div class="row-wrap" style="justify-content: space-between">
                    <span class="muted-text">同行高频搜索热词（点击可添加到写稿角度）：</span>
                    <button
                      v-if="strategyRec.top_competitors.length"
                      type="button"
                      class="btn btn-ghost btn-sm"
                      @click="showCompetitorSamples = !showCompetitorSamples"
                    >
                      {{ showCompetitorSamples ? '收起' : '查看' }}头部同行样本（{{ strategyRec.top_competitors.length }}）
                    </button>
                  </div>
                  <div class="row-wrap">
                    <button
                      v-for="kw in strategyRec.hot_keywords"
                      :key="kw.term"
                      type="button"
                      class="kw-chip"
                      :class="{ 'kw-chip-matched': kw.in_offer }"
                      :title="`命中 ${kw.item_hits} 条同行 · 想要权重 ${kw.want_weight}`"
                      @click="appendKeywordToAngle(kw.term)"
                    >
                      <span>{{ kw.term }}</span>
                      <span class="kw-chip-meta">
                        {{ kw.item_hits }}条<template v-if="kw.want_weight > 0">·{{ kw.want_weight }}想要</template>
                      </span>
                    </button>
                  </div>
                </div>

                <div v-if="showCompetitorSamples && strategyRec.top_competitors.length" class="peer-list">
                  <div
                    v-for="peer in strategyRec.top_competitors"
                    :key="peer.item_id"
                    class="peer-row"
                  >
                    <span class="peer-title">{{ peer.title }}</span>
                    <span class="peer-meta mono">
                      <template v-if="peer.price_fen !== null">{{ formatFenYuanText(peer.price_fen) }}</template>
                      <template v-else>价缺失</template>
                      · {{ peer.want_count ?? '—' }}想要 · {{ peer.view_count ?? '—' }}浏览
                    </span>
                  </div>
                </div>
              </div>

              <!-- Recommended Traffic & Draft Directions -->
              <div class="direction-grid">
                <article
                  v-for="(dir, idx) in strategyRec.traffic_directions"
                  :key="`${dir.name}-${idx}`"
                  class="direction-card"
                >
                  <div class="row-wrap" style="justify-content: space-between; align-items: flex-start">
                    <strong class="direction-name">{{ dir.name }}</strong>
                    <button
                      type="button"
                      class="btn btn-accent btn-sm"
                      :disabled="busyDraft"
                      @click="handleGenerateFromDirection(dir)"
                    >
                      <Sparkles :size="12" />
                      按此方向写草稿
                    </button>
                  </div>
                  <div class="muted-text"><strong>目标买家：</strong>{{ dir.target_buyer }}</div>
                  <div class="row-wrap">
                    <span
                      v-for="term in dir.recommended_keywords"
                      :key="term"
                      class="badge badge-info"
                    >
                      {{ term }}
                    </span>
                  </div>
                  <div class="direction-title-box">
                    <span class="muted-text">参考标题思路：</span>{{ dir.title_example }}
                  </div>
                  <div class="muted-text">{{ dir.rationale }}</div>
                  <div class="direction-cta"><strong>转化提示：</strong>{{ dir.cta_tip }}</div>
                </article>
              </div>

              <!-- Self-Evolving Agent Memory (Playbook + 7d Trial Learning) -->
              <div class="panel-subtle panel-body stack-sm">
                <div class="row-wrap" style="justify-content: space-between">
                  <div class="row-wrap">
                    <Brain :size="14" style="color: var(--primary)" />
                    <strong style="font-size: 12.5px">
                      Agent 进化记忆库（{{ playbookRules.length }} 条生效，每次写稿自动注入）
                    </strong>
                  </div>
                  <span class="muted-text">
                    历史已测链接 {{ strategyRec.learning_summary.observed_publications }}/{{ strategyRec.learning_summary.total_publications }}
                  </span>
                </div>

                <div class="muted-text">{{ strategyRec.learning_summary.status_note }}</div>

                <div v-if="playbookRules.length" class="playbook-list">
                  <div v-for="rule in playbookRules" :key="rule.id" class="playbook-item">
                    <div class="row-wrap" style="gap: 6px; flex: 1; min-width: 0">
                      <span class="badge badge-success">{{ RULE_TYPE_LABELS[rule.rule_type] }}</span>
                      <span class="badge badge-neutral">{{ PLAYBOOK_SOURCE_LABELS[rule.source] }}</span>
                      <span class="playbook-content">{{ rule.content }}</span>
                    </div>
                    <button
                      type="button"
                      class="btn btn-ghost btn-sm"
                      title="删除规则"
                      @click="handleDeletePlaybookRule(rule.id)"
                    >
                      <Trash2 :size="12" />
                    </button>
                  </div>
                </div>

                <form class="playbook-add-row" @submit.prevent="handleAddPlaybookRule">
                  <select v-model="newRuleForm.rule_type" class="select" style="width: 120px">
                    <option value="title_formula">标题公式</option>
                    <option value="keyword">核心热词</option>
                    <option value="traffic_angle">流量方向</option>
                    <option value="winning_pattern">测款胜出</option>
                    <option value="avoid">避坑规则</option>
                  </select>
                  <input
                    v-model="newRuleForm.content"
                    class="input"
                    style="flex: 1"
                    placeholder="手动沉淀一条闲鱼运营经验（如：标题前12字必须带 Seedance 2.5 + 即梦）"
                  />
                  <button
                    type="submit"
                    class="btn btn-sm"
                    :disabled="!newRuleForm.content.trim()"
                  >
                    <Plus :size="13" />
                    沉淀规则
                  </button>
                </form>
              </div>
            </template>
          </div>

          <!-- Draft Generator & Immutable Revision Editor -->
          <div class="panel panel-body stack-md">
            <div class="row-wrap" style="justify-content: space-between">
              <div class="row-wrap">
                <h2 class="panel-title">上架草稿（{{ drafts.length }}）</h2>
                <button
                  v-for="d in drafts"
                  :key="d.draft_id"
                  type="button"
                  class="btn btn-sm"
                  :class="{ 'btn-primary': d.draft_id === currentDraftDetail?.draft_id }"
                  @click="selectDraft(d.draft_id)"
                >
                  {{ d.version_label }} · {{ d.title.slice(0, 12) }}
                </button>
              </div>

              <div class="row-wrap">
                <select
                  v-model="selectedEvidenceRunId"
                  class="select"
                  style="width: auto; min-width: 190px"
                  aria-label="可选参考市场证据批次"
                >
                  <option value="">不指定市场证据批次</option>
                  <option v-for="r in marketEvidenceRuns" :key="r.id" :value="r.id">
                    市场批次 #{{ r.id }} · {{ r.source_name }}
                  </option>
                </select>
                <input
                  v-model="angleHint"
                  class="input"
                  style="width: 220px"
                  placeholder="写稿方向 / 热词（可点上方推荐）"
                />
                <button
                  type="button"
                  class="btn btn-accent"
                  :disabled="!isModelReadyToGenerate || busyDraft"
                  @click="handleGenerateDraft"
                >
                  <Sparkles :size="14" />
                  {{ busyDraft ? '生成中...' : '生成新草稿' }}
                </button>
              </div>
            </div>

            <div v-if="draftJob" class="panel-subtle panel-body stack-sm">
              <div class="row-wrap" style="justify-content: space-between">
                <div class="row-wrap">
                  <strong style="font-size: 12.5px">草稿生成任务</strong>
                  <span class="mono">{{ draftJob.id.slice(0, 12) }}</span>
                </div>
                <span class="badge" :class="jobStatusMeta(draftJob.status).cls">
                  {{ jobStatusMeta(draftJob.status).label }}
                </span>
              </div>
              <div
                v-if="draftJob.status === 'failed' && draftJob.error"
                style="color: var(--status-danger); font-size: 12.5px"
              >
                {{ draftJob.error.message }}
              </div>
            </div>

            <div v-if="!currentDraftDetail" class="empty-state">
              <h3>当前模型暂无草稿</h3>
              <p>补齐上方交付方案后，点击右上角「生成新草稿」即可创建首个可编辑修订版本。</p>
            </div>

            <template v-else>
              <!-- Revision History Bar -->
              <div class="panel-subtle panel-body stack-sm">
                <div class="row-wrap" style="justify-content: space-between">
                  <div class="row-wrap">
                    <History :size="14" />
                    <strong style="font-size: 12.5px">
                      修订历史（共 {{ currentDraftDetail.revisions.length }} 版，已上架链接保持原绑定修订）
                    </strong>
                  </div>
                  <div class="row-wrap">
                    <span class="badge badge-neutral">
                      展示标价：{{ activeDisplayedRevision?.price_display || '—' }}
                    </span>
                    <span class="badge badge-neutral">
                      来源：{{ activeDisplayedRevision?.generator_source }}
                    </span>
                    <span v-if="activeDisplayedRevision?.evidence_run_id" class="badge badge-info">
                      证据批次 #{{ activeDisplayedRevision.evidence_run_id }}
                    </span>
                  </div>
                </div>

                <div class="row-wrap">
                  <button
                    v-for="(rev, idx) in currentDraftDetail.revisions"
                    :key="rev.revision_id"
                    type="button"
                    class="btn btn-sm"
                    :class="{
                      'btn-primary': rev.revision_id === activeDisplayedRevision?.revision_id,
                    }"
                    @click="selectRevision(rev.revision_id)"
                  >
                    Rev #{{ idx + 1 }} · {{ rev.revision_id.slice(0, 6) }}
                    <span
                      v-if="rev.revision_id === currentDraftDetail.latest_revision_id"
                      class="badge badge-success"
                    >
                      最新
                    </span>
                  </button>
                </div>
              </div>

              <div v-if="isViewingHistorical" class="banner banner-info">
                <span>
                  当前正在只读查看历史修订（<span class="mono">{{ viewingRevision?.revision_id.slice(0, 8) }}</span>），保存修订请切回最新版本。
                </span>
                <button
                  type="button"
                  class="btn btn-sm"
                  @click="selectRevision(currentDraftDetail.latest_revision_id)"
                >
                  切回最新修订
                </button>
              </div>

              <div v-if="revisionConflict" class="banner banner-danger">
                <span>该草稿已有更新的修订版本，请先重新加载最新版本后再编辑保存。</span>
                <button
                  type="button"
                  class="btn btn-sm"
                  @click="selectDraft(currentDraftDetail.draft_id)"
                >
                  <RefreshCw :size="13" />
                  重新加载最新版本
                </button>
              </div>

              <div
                v-if="activeDisplayedRevision?.compliance_warnings.length"
                class="banner banner-warning"
              >
                <span>{{ activeDisplayedRevision.compliance_warnings.join('；') }}</span>
              </div>

              <div>
                <label class="field-label">商品标题（不超过 30 字建议，手动核对后发布）</label>
                <input
                  v-model="draftForm.title"
                  class="input"
                  :disabled="isViewingHistorical"
                  placeholder="输入闲鱼商品标题"
                />
              </div>

              <div class="two-col">
                <div>
                  <label class="field-label">详情正文（末尾交付事实区由已确认交付方案自动维护）</label>
                  <textarea
                    v-model="draftForm.description"
                    rows="9"
                    class="textarea"
                    :disabled="isViewingHistorical"
                  />
                </div>
                <div class="stack-sm">
                  <div>
                    <label class="field-label">核心卖点（每行一条）</label>
                    <textarea
                      v-model="draftForm.selling_points_text"
                      rows="6"
                      class="textarea"
                      :disabled="isViewingHistorical"
                    />
                  </div>
                  <div v-if="activeDisplayedRevision?.cover_layout_notes">
                    <div class="row-wrap" style="justify-content: space-between; margin-bottom: 4px">
                      <label class="field-label" style="margin-bottom: 0">闲鱼首图大字排版建议</label>
                      <button
                        type="button"
                        class="btn btn-ghost btn-sm"
                        @click="copyText(activeDisplayedRevision.cover_layout_notes, '首图建议')"
                      >
                        <Copy :size="12" />
                        复制首图建议
                      </button>
                    </div>
                    <div class="panel-subtle panel-body muted-text" style="white-space: pre-line">
                      {{ activeDisplayedRevision.cover_layout_notes }}
                    </div>
                  </div>
                </div>
              </div>

              <div class="row-wrap" style="justify-content: space-between">
                <button
                  type="button"
                  class="btn btn-primary"
                  :disabled="
                    isViewingHistorical ||
                    busySaveRevision ||
                    !draftForm.title.trim() ||
                    !draftForm.description.trim()
                  "
                  @click="handleSaveRevision"
                >
                  <Save :size="14" />
                  {{ busySaveRevision ? '保存中...' : '保存为新修订' }}
                </button>
                <div class="row-wrap">
                  <button
                    type="button"
                    class="btn btn-sm"
                    :disabled="!draftForm.title"
                    @click="copyText(draftForm.title, '标题')"
                  >
                    <Copy :size="13" />
                    复制标题
                  </button>
                  <button
                    type="button"
                    class="btn btn-sm"
                    :disabled="!draftForm.description"
                    @click="copyText(`${draftForm.title}\n\n${draftForm.description}`, '标题与正文')"
                  >
                    <Copy :size="13" />
                    复制完整文案
                  </button>
                </div>
              </div>
            </template>
          </div>
        </section>
      </div>

      <!-- 7-Day Listing Binding & Valid Inquiry Tracking -->
      <section class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">上架链接登记与前 7 天测款对比</h2>
            <span class="muted-text">
              登记时固定草稿修订与当地时区；有效咨询按日求和，浏览与想要取 7 天窗口内最近一次已填值；留空表示「未记录」，与 <code>0</code> 严格分开。
            </span>
          </div>
        </div>

        <div class="panel-body stack-md">
          <div class="two-col">
            <form class="panel-subtle panel-body stack-sm" @submit.prevent="handleBindPublication">
              <strong style="font-size: 13px">
                <Link2 :size="14" style="vertical-align: -2px; margin-right: 4px" />
                1. 登记手动上架的闲鱼链接与草稿修订
              </strong>
              <div class="two-col">
                <div>
                  <label class="field-label">绑定草稿修订版本</label>
                  <select v-model="bindForm.draft_revision_id" class="select">
                    <option value="" disabled>请选择草稿修订</option>
                    <option
                      v-for="opt in draftRevisionOptions"
                      :key="opt.revision_id"
                      :value="opt.revision_id"
                    >
                      {{ opt.label }}
                    </option>
                  </select>
                </div>
                <div>
                  <label class="field-label">上架时间（本地时间，提交转为 RFC 3339）</label>
                  <input
                    v-model="bindForm.published_at_local"
                    type="datetime-local"
                    class="input"
                    required
                  />
                </div>
              </div>
              <div>
                <label class="field-label">闲鱼商品详情链接（支持 goofish.com / 2.taobao.com）</label>
                <input
                  v-model="bindForm.listing_url"
                  class="input"
                  required
                  placeholder="https://www.goofish.com/item?id=..."
                />
              </div>
              <button
                type="submit"
                class="btn btn-primary btn-sm"
                :disabled="!bindForm.draft_revision_id"
              >
                登记上架链接
              </button>
            </form>

            <form class="panel-subtle panel-body stack-sm" @submit.prevent="handleSaveDailyResult">
              <strong style="font-size: 13px">2. 录入每日浏览、想要与新增有效咨询</strong>
              <div class="two-col">
                <div>
                  <label class="field-label">选择已登记链接</label>
                  <select v-model="metricForm.publication_id" class="select">
                    <option value="" disabled>请选择上架记录</option>
                    <option v-for="pub in publications" :key="pub.id" :value="pub.id">
                      {{ pub.model_name }} · {{ pub.draft_version_snapshot }} ({{ pub.published_date }})
                    </option>
                  </select>
                </div>
                <div>
                  <label class="field-label">记录自然日（按上架时区）</label>
                  <input v-model="metricForm.record_date" type="date" class="input" required />
                </div>
              </div>
              <div v-if="selectedMetricPublication" class="muted-text">
                上架日期：{{ selectedMetricPublication.published_date }}
                <span v-if="selectedMetricPublication.timezone">
                  （时区：{{ selectedMetricPublication.timezone }}）
                </span>
              </div>
              <div class="three-col">
                <div>
                  <label class="field-label">累计浏览（留空=未记）</label>
                  <input v-model="metricForm.views" type="number" min="0" class="input" placeholder="未记录" />
                </div>
                <div>
                  <label class="field-label">累计想要（留空=未记）</label>
                  <input v-model="metricForm.wants" type="number" min="0" class="input" placeholder="未记录" />
                </div>
                <div>
                  <label class="field-label">当日首次有效咨询买家</label>
                  <input
                    v-model="metricForm.new_qualified_buyers"
                    type="number"
                    min="0"
                    class="input"
                    placeholder="未记录"
                  />
                </div>
              </div>
              <button
                type="submit"
                class="btn btn-primary btn-sm"
                :disabled="!metricForm.publication_id"
              >
                保存当日数据
              </button>
            </form>
          </div>

          <div class="row-wrap" style="justify-content: space-between">
            <strong style="font-size: 13px">
              已登记商品前 7 天对比（已勾选 {{ selectedCompareIds.length }} / {{ publications.length }} 条）
            </strong>
            <div class="row-wrap">
              <button type="button" class="btn btn-sm" @click="selectAllCompare">全选对比</button>
              <button
                type="button"
                class="btn btn-sm"
                :disabled="!selectedModel"
                @click="selectModelCompareOnly"
              >
                仅看当前模型
              </button>
            </div>
          </div>

          <div class="table-wrap panel">
            <table class="data-table">
              <thead>
                <tr>
                  <th>对比</th>
                  <th>模型与绑定草稿修订</th>
                  <th>闲鱼链接与 7 天窗口</th>
                  <th class="num-col">窗口进度</th>
                  <th class="num-col">前 7 天有效咨询</th>
                  <th class="num-col">最近累计想要</th>
                  <th class="num-col">最近累计浏览</th>
                  <th>日明细</th>
                </tr>
              </thead>
              <tbody>
                <template v-for="{ publication: pub, selected, metrics } in comparisonRows" :key="pub.id">
                  <tr>
                    <td>
                      <input
                        type="checkbox"
                        :checked="selected"
                        :aria-label="`对比 ${pub.model_name} ${pub.draft_version_snapshot}`"
                        @change="toggleCompareSelection(pub.id)"
                      />
                    </td>
                    <td>
                      <div class="row-wrap">
                        <strong>{{ pub.model_name }}</strong>
                        <span class="badge badge-neutral">{{ pub.draft_version_snapshot }}</span>
                        <span v-if="pub.draft_revision_id" class="mono muted-text">
                          {{ pub.draft_revision_id.slice(0, 8) }}
                        </span>
                        <span v-if="pub.legacy_snapshot_limited" class="badge badge-warning">
                          旧快照
                        </span>
                      </div>
                      <div class="muted-text">{{ pub.draft_title_snapshot }}</div>
                    </td>
                    <td>
                      <a :href="pub.listing_url" target="_blank" rel="noopener noreferrer">
                        打开闲鱼链接 <ExternalLink :size="12" />
                      </a>
                      <div v-if="pub.item_id" class="mono muted-text">ID: {{ pub.item_id }}</div>
                      <div class="muted-text">
                        窗口：{{
                          metrics
                            ? `${metrics.window_start_date} ~ ${metrics.window_end_date}`
                            : `上架：${pub.published_date}`
                        }}
                        <span v-if="pub.timezone">· {{ pub.timezone }}</span>
                      </div>
                    </td>
                    <td class="num-col">
                      <template v-if="metrics">
                        <span>第 {{ metrics.days_elapsed }}/7 天</span>
                        <div class="muted-text">有效咨询已记 {{ metrics.inquiry_days_observed }} 天</div>
                      </template>
                      <span v-else class="muted-text">未纳入对比</span>
                    </td>
                    <td class="num-col">
                      <MetricValue
                        v-if="metrics"
                        :value="metrics.qualified_inquiries"
                        missing-label="未记录"
                      />
                      <span v-else class="muted-text">—</span>
                    </td>
                    <td class="num-col">
                      <MetricValue v-if="metrics" :value="metrics.latest_wants" missing-label="未记录" />
                      <span v-else class="muted-text">—</span>
                    </td>
                    <td class="num-col">
                      <MetricValue v-if="metrics" :value="metrics.latest_views" missing-label="未记录" />
                      <span v-else class="muted-text">—</span>
                    </td>
                    <td>
                      <button
                        type="button"
                        class="btn btn-ghost btn-sm"
                        @click="toggleDailyBreakdown(pub.id)"
                      >
                        <ChevronDown v-if="expandedPubId === pub.id" :size="14" />
                        <ChevronRight v-else :size="14" />
                        日明细
                      </button>
                    </td>
                  </tr>

                  <tr v-if="expandedPubId === pub.id">
                    <td colspan="8" style="background: var(--surface); padding: 12px 16px">
                      <div v-if="loadingDailyPubId === pub.id" class="muted-text">加载每日记录中...</div>
                      <div v-else class="stack-sm">
                        <div class="row-wrap" style="justify-content: space-between">
                          <strong style="font-size: 12px">
                            {{ pub.model_name }}（{{ pub.draft_version_snapshot }}）每日测款记录
                            <span v-if="pub.published_at" class="mono muted-text">
                              · 上架于 {{ formatUtcDisplay(pub.published_at) }}
                            </span>
                          </strong>
                        </div>
                        <div
                          v-if="!dailyResultsByPubId[pub.id]?.items.length"
                          class="muted-text"
                        >
                          暂无每日测款记录，可在上方表单按自然日录入。
                        </div>
                        <div
                          v-for="item in dailyResultsByPubId[pub.id]?.items || []"
                          :key="item.date"
                          class="row-wrap"
                          style="gap: 14px; font-size: 12.5px"
                        >
                          <span class="mono">{{ item.date }}</span>
                          <span>浏览：<MetricValue :value="item.views" missing-label="未记" /></span>
                          <span>想要：<MetricValue :value="item.wants" missing-label="未记" /></span>
                          <span>
                            有效咨询：<MetricValue :value="item.new_qualified_buyers" missing-label="未记" />
                          </span>
                          <button
                            type="button"
                            class="btn btn-ghost btn-sm"
                            @click="prefillDailyEntry(pub.id, item)"
                          >
                            回填编辑
                          </button>
                        </div>
                      </div>
                    </td>
                  </tr>
                </template>
                <tr v-if="!publications.length">
                  <td colspan="8" class="muted-text" style="text-align: center; padding: 20px">
                    暂无已登记的线上闲鱼商品链接，请先在上方绑定草稿修订与闲鱼详情链接。
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.draft-workspace {
  display: grid;
  grid-template-columns: 240px minmax(0, 1fr);
  gap: var(--space-4);
  align-items: start;
}

.model-rail {
  overflow: hidden;
}

.rail-list {
  display: flex;
  flex-direction: column;
  padding: var(--space-2);
  gap: 4px;
}

.rail-item {
  width: 100%;
  text-align: left;
  padding: 9px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid transparent;
  background: transparent;
}

.rail-item:hover {
  background: var(--surface-hover);
}

.rail-item.active {
  background: var(--primary-soft);
  border-color: var(--primary);
}

.rail-name {
  font-weight: 600;
  font-size: 13px;
}

.confirmed-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: var(--space-2);
  font-size: 12.5px;
}

.two-col {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-3);
}

.three-col {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: var(--space-3);
}

.muted-text {
  font-size: 12px;
  color: var(--muted);
}

.kw-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--surface);
  font-size: 12px;
  cursor: pointer;
}

.kw-chip:hover {
  border-color: var(--primary);
  background: var(--primary-soft);
}

.kw-chip-matched {
  border-color: var(--primary);
}

.kw-chip-meta {
  font-size: 11px;
  color: var(--muted);
}

.peer-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  border-top: 1px dashed var(--border);
  padding-top: 8px;
}

.peer-row {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  font-size: 12px;
}

.peer-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.peer-meta {
  color: var(--muted);
  white-space: nowrap;
}

.direction-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: var(--space-3);
}

.direction-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
}

.direction-name {
  font-size: 13px;
}

.direction-title-box {
  font-size: 12px;
  padding: 6px 8px;
  border-radius: var(--radius-sm);
  background: var(--bg);
}

.direction-cta {
  font-size: 12px;
  color: var(--primary);
}

.playbook-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.playbook-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 8px;
  border-radius: var(--radius-sm);
  background: var(--surface);
  border: 1px solid var(--border);
  font-size: 12px;
}

.playbook-content {
  word-break: break-word;
}

.playbook-add-row {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

@media (max-width: 1024px) {
  .draft-workspace,
  .two-col,
  .three-col {
    grid-template-columns: 1fr;
  }
}
</style>

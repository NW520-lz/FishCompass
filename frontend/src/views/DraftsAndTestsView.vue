<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  ExternalLink,
  Link2,
  Plus,
  Save,
  Settings,
  Sparkles,
} from 'lucide-vue-next';
import { api, ApiError } from '@/api/client';
import { useToast } from '@/composables/useToast';
import type {
  AiSettings,
  CompetitorInsights,
  ListingComparisonRow,
  ListingDraft,
  MonitoredModel,
} from '@/types/api';
import MetricValue from '@/components/MetricValue.vue';

const route = useRoute();
const router = useRouter();
const { push } = useToast();

const models = ref<MonitoredModel[]>([]);
const selectedModelId = ref<number | null>(null);
const drafts = ref<ListingDraft[]>([]);
const selectedDraftId = ref<number | null>(null);
const insights = ref<CompetitorInsights | null>(null);
const comparisons = ref<ListingComparisonRow[]>([]);
const aiSettings = ref<AiSettings | null>(null);
const showAiSettings = ref(false);
const busyDraft = ref(false);
const angleHint = ref('');

const aiForm = reactive({
  base_url: '',
  api_key: '',
  model_name: 'deepseek-chat',
  temperature: 0.6,
});

const draftForm = reactive({
  version_label: '',
  title: '',
  price_display: '',
  selling_points_text: '',
  body: '',
  cover_layout_notes: '',
  status: 'draft' as 'draft' | 'published' | 'archived',
});

const bindForm = reactive({
  draft_id: 0,
  xianyu_url: '',
  published_at: new Date().toISOString().slice(0, 10),
  notes: '',
});

const metricForm = reactive({
  listing_id: 0,
  record_date: new Date().toISOString().slice(0, 10),
  views: '' as string,
  wants: '' as string,
  valid_inquiries: '' as string,
  notes: '',
});

const selectedModel = computed(
  () => models.value.find((m) => m.id === selectedModelId.value) || null
);

const currentDraft = computed(
  () => drafts.value.find((d) => d.id === selectedDraftId.value) || null
);

function syncDraftForm(draft: ListingDraft | null) {
  if (!draft) {
    draftForm.version_label = '';
    draftForm.title = '';
    draftForm.price_display = '';
    draftForm.selling_points_text = '';
    draftForm.body = '';
    draftForm.cover_layout_notes = '';
    draftForm.status = 'draft';
    return;
  }
  draftForm.version_label = draft.version_label;
  draftForm.title = draft.title;
  draftForm.price_display = draft.price_display;
  draftForm.selling_points_text = draft.selling_points.join('\n');
  draftForm.body = draft.body;
  draftForm.cover_layout_notes = draft.cover_layout_notes;
  draftForm.status = draft.status;
  bindForm.draft_id = draft.id;
}

async function loadModelWorkspace(modelId: number) {
  const [draftList, samplesResp, cmpList] = await Promise.all([
    api.getDrafts(modelId),
    api.getModelSamples(modelId),
    api.getListingsCompare(),
  ]);
  drafts.value = draftList;
  insights.value = samplesResp.insights;
  comparisons.value = cmpList;

  if (draftList.length > 0) {
    selectedDraftId.value = draftList[0].id;
    syncDraftForm(draftList[0]);
  } else {
    selectedDraftId.value = null;
    syncDraftForm(null);
  }

  if (cmpList.length > 0 && !metricForm.listing_id) {
    metricForm.listing_id = cmpList[0].listing.id;
  }
}

watch(selectedDraftId, (id) => {
  const found = drafts.value.find((d) => d.id === id) || null;
  syncDraftForm(found);
});

watch(selectedModelId, (id) => {
  if (id !== null) {
    void loadModelWorkspace(id);
  }
});

onMounted(async () => {
  const [modelList, aiCfg, cmpList] = await Promise.all([
    api.getModels(),
    api.getAiSettings(),
    api.getListingsCompare(),
  ]);
  models.value = modelList;
  aiSettings.value = aiCfg;
  aiForm.base_url = aiCfg.base_url;
  aiForm.model_name = aiCfg.model_name;
  aiForm.temperature = aiCfg.temperature;
  comparisons.value = cmpList;
  if (cmpList.length > 0) {
    metricForm.listing_id = cmpList[0].listing.id;
  }

  const qModelId = Number(route.query.modelId);
  if (qModelId && modelList.some((m) => m.id === qModelId)) {
    selectedModelId.value = qModelId;
  } else if (modelList.length > 0) {
    const firstReady = modelList.find((m) => m.readiness.ready) || modelList[0];
    selectedModelId.value = firstReady.id;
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
    push(err instanceof Error ? err.message : '保存 AI 配置失败', 'error');
  }
}

async function handleGenerateDraft() {
  if (!selectedModel.value) return;
  busyDraft.value = true;
  try {
    const created = await api.generateDraft(selectedModel.value.id, {
      angle_hint: angleHint.value,
    });
    angleHint.value = '';
    drafts.value = await api.getDrafts(selectedModel.value.id);
    selectedDraftId.value = created.id;
    syncDraftForm(created);
    push(`已生成草稿 ${created.version_label}`, 'success');
  } catch (err) {
    if (err instanceof ApiError && err.status === 422) {
      push(err.message, 'error');
    } else {
      push(err instanceof Error ? err.message : '生成草稿失败', 'error');
    }
  } finally {
    busyDraft.value = false;
  }
}

async function handleSaveDraft(asNewVersion = false) {
  if (!selectedModel.value) return;
  const sellingPoints = draftForm.selling_points_text
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean);
  try {
    if (asNewVersion || !selectedDraftId.value) {
      const created = await api.createManualDraft(selectedModel.value.id, {
        version_label: asNewVersion
          ? `${draftForm.version_label || 'v1'}-copy`
          : draftForm.version_label || 'v1',
        title: draftForm.title,
        price_display: draftForm.price_display,
        body: draftForm.body,
        selling_points: sellingPoints,
        cover_layout_notes: draftForm.cover_layout_notes,
        status: draftForm.status,
      });
      drafts.value = await api.getDrafts(selectedModel.value.id);
      selectedDraftId.value = created.id;
      syncDraftForm(created);
      push(`已保存新草稿版本 ${created.version_label}`, 'success');
    } else {
      const updated = await api.updateDraft(selectedDraftId.value, {
        version_label: draftForm.version_label,
        title: draftForm.title,
        price_display: draftForm.price_display,
        body: draftForm.body,
        selling_points: sellingPoints,
        cover_layout_notes: draftForm.cover_layout_notes,
        status: draftForm.status,
      });
      drafts.value = await api.getDrafts(selectedModel.value.id);
      syncDraftForm(updated);
      push('草稿修改已保存', 'success');
    }
  } catch (err) {
    push(err instanceof Error ? err.message : '保存草稿失败', 'error');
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

async function handleBindListing() {
  if (!bindForm.draft_id) {
    push('请先选择要关联的草稿版本', 'error');
    return;
  }
  try {
    const created = await api.createListing({
      draft_id: bindForm.draft_id,
      xianyu_url: bindForm.xianyu_url,
      published_at: bindForm.published_at,
      status: 'active',
      notes: bindForm.notes,
    });
    bindForm.xianyu_url = '';
    bindForm.notes = '';
    comparisons.value = await api.getListingsCompare();
    metricForm.listing_id = created.id;
    push('已关联线上闲鱼商品链接', 'success');
  } catch (err) {
    push(err instanceof Error ? err.message : '关联上架链接失败', 'error');
  }
}

function parseOptionalCount(raw: string): number | null {
  const trimmed = raw.trim();
  if (trimmed === '') return null;
  const parsed = Number(trimmed);
  if (!Number.isInteger(parsed) || parsed < 0) {
    throw new Error('浏览、想要和有效咨询必须是非负整数，或留空表示未记录');
  }
  return parsed;
}

async function handleSaveMetric() {
  if (!metricForm.listing_id) {
    push('请先选择或关联一条已上架商品链接', 'error');
    return;
  }
  try {
    await api.upsertDailyMetric(metricForm.listing_id, metricForm.record_date, {
      views: parseOptionalCount(metricForm.views),
      wants: parseOptionalCount(metricForm.wants),
      valid_inquiries: parseOptionalCount(metricForm.valid_inquiries),
      notes: metricForm.notes,
    });
    comparisons.value = await api.getListingsCompare();
    push(`已保存 ${metricForm.record_date} 测款数据`, 'success');
  } catch (err) {
    push(err instanceof Error ? err.message : '保存测款数据失败', 'error');
  }
}
</script>

<template>
  <div class="stack-md">
    <header class="page-header">
      <div>
        <h1 class="page-title">草稿与测款</h1>
        <p class="page-subtitle">
          仅对已接入且补全交付规格的模型生成合规草稿；手动上架后按闲鱼链接记录每日数据，统一比较前 7 天有效咨询。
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
      <p>请先在「模型与采集设置」创建模型，或去「机会榜」加载离线演示数据。</p>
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
                    m.readiness.ready
                      ? 'badge-success'
                      : m.is_integrated
                        ? 'badge-warning'
                        : 'badge-neutral'
                  "
                >
                  {{
                    m.readiness.ready
                      ? '可生成草稿'
                      : m.is_integrated
                        ? `待补 ${m.readiness.missing_items.length} 项`
                        : '未接入观察中'
                  }}
                </span>
              </div>
            </button>
          </div>
        </aside>

        <!-- Right Draft Editor + Competitor Insights -->
        <section v-if="selectedModel" class="stack-md">
          <!-- Readiness Gate Banner -->
          <div
            class="banner"
            :class="selectedModel.readiness.ready ? 'banner-info' : 'banner-warning'"
          >
            <div class="row-wrap">
              <CheckCircle2 v-if="selectedModel.readiness.ready" :size="16" />
              <AlertTriangle v-else :size="16" />
              <template v-if="selectedModel.readiness.ready">
                <span>
                  <strong>{{ selectedModel.name }}</strong> 已接入且交付与合规项齐全，可生成或编辑上架草稿。
                </span>
              </template>
              <template v-else>
                <span>
                  <strong>{{ selectedModel.name }} 暂不可生成草稿：</strong>缺少
                  {{ selectedModel.readiness.missing_items.join('、') }}
                </span>
              </template>
            </div>
            <button
              type="button"
              class="btn btn-sm"
              @click="router.push('/models?tab=models')"
            >
              去补齐模型规格
            </button>
          </div>

          <!-- Competitor Insights & Confirmed Spec Summary -->
          <div class="panel panel-body stack-sm">
            <div class="row-wrap" style="justify-content: space-between">
              <strong style="font-size: 13px">同行关键词与我方已确认规格</strong>
              <span class="muted-text">草稿定价与承诺仅读取下方已确认字段</span>
            </div>
            <div v-if="insights" class="row-wrap">
              <span class="muted-text">同行高频词：</span>
              <span v-for="kw in insights.top_keywords.slice(0, 6)" :key="kw" class="badge badge-neutral">
                {{ kw }}
              </span>
              <span v-for="sp in insights.selling_points.slice(0, 3)" :key="sp" class="badge badge-info">
                {{ sp }}
              </span>
            </div>
            <div class="confirmed-grid">
              <div><span class="muted-text">计费：</span>{{ selectedModel.billing_unit || '未填' }}</div>
              <div><span class="muted-text">售价：</span>{{ selectedModel.price_tiers || '未填' }}</div>
              <div><span class="muted-text">交付：</span>{{ selectedModel.delivery_method || '未填' }}</div>
              <div><span class="muted-text">限制：</span>{{ selectedModel.usage_limits || '未填' }}</div>
            </div>
          </div>

          <!-- Draft Generator & Multi-Version Editor -->
          <div class="panel panel-body stack-md">
            <div class="row-wrap" style="justify-content: space-between">
              <div class="row-wrap">
                <h2 class="panel-title">上架草稿版本（{{ drafts.length }}）</h2>
                <button
                  v-for="d in drafts"
                  :key="d.id"
                  type="button"
                  class="btn btn-sm"
                  :class="{ 'btn-primary': d.id === selectedDraftId }"
                  @click="selectedDraftId = d.id"
                >
                  {{ d.version_label }}
                </button>
              </div>

              <div class="row-wrap">
                <input
                  v-model="angleHint"
                  class="input"
                  style="width: 190px"
                  placeholder="可选切入角度，如：Cursor专享"
                />
                <button
                  type="button"
                  class="btn btn-accent"
                  :disabled="!selectedModel.readiness.ready || busyDraft"
                  @click="handleGenerateDraft"
                >
                  <Sparkles :size="14" />
                  生成新草稿
                </button>
              </div>
            </div>

            <div v-if="currentDraft?.compliance_warnings.length" class="banner banner-warning">
              <span>{{ currentDraft.compliance_warnings.join('；') }}</span>
            </div>

            <div class="three-col">
              <div>
                <label class="field-label">版本标签</label>
                <input v-model="draftForm.version_label" class="input" placeholder="v1" />
              </div>
              <div>
                <label class="field-label">闲鱼展示标价</label>
                <input v-model="draftForm.price_display" class="input" placeholder="9.9" />
              </div>
              <div>
                <label class="field-label">状态</label>
                <select v-model="draftForm.status" class="select">
                  <option value="draft">草稿中</option>
                  <option value="published">已发布</option>
                  <option value="archived">已归档</option>
                </select>
              </div>
            </div>

            <div>
              <label class="field-label">商品标题（建议 30 字以内，可手动修改）</label>
              <input v-model="draftForm.title" class="input" placeholder="生成或手写闲鱼标题" />
            </div>

            <div class="two-col">
              <div>
                <label class="field-label">详情正文（复制后在闲鱼 App 手动发布）</label>
                <textarea v-model="draftForm.body" rows="8" class="textarea" />
              </div>
              <div class="stack-sm">
                <div>
                  <label class="field-label">核心卖点（每行一条）</label>
                  <textarea v-model="draftForm.selling_points_text" rows="4" class="textarea" />
                </div>
                <div>
                  <label class="field-label">主图排版建议</label>
                  <textarea v-model="draftForm.cover_layout_notes" rows="3" class="textarea" />
                </div>
              </div>
            </div>

            <div class="row-wrap" style="justify-content: space-between">
              <div class="row-wrap">
                <button
                  type="button"
                  class="btn btn-primary"
                  :disabled="!selectedModel.readiness.ready || !draftForm.title"
                  @click="handleSaveDraft(false)"
                >
                  <Save :size="14" />
                  保存修改
                </button>
                <button
                  type="button"
                  class="btn"
                  :disabled="!selectedModel.readiness.ready || !draftForm.title"
                  @click="handleSaveDraft(true)"
                >
                  <Plus :size="14" />
                  另存为新版本
                </button>
              </div>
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
                  :disabled="!draftForm.body"
                  @click="copyText(`${draftForm.title}\n\n${draftForm.body}`, '标题与正文')"
                >
                  <Copy :size="13" />
                  复制完整文案
                </button>
              </div>
            </div>
          </div>
        </section>
      </div>

      <!-- 7-Day Listing Binding & Valid Inquiry Tracking -->
      <section class="panel">
        <div class="panel-header">
          <div>
            <h2 class="panel-title">上架链接绑定与前 7 天测款对比</h2>
            <span class="muted-text">
              有效咨询按同一商品下的去重买家数统计；留空表示「未记录」，与明确录入的 <code>0</code> 分开显示。
            </span>
          </div>
        </div>

        <div class="panel-body stack-md">
          <div class="two-col">
            <form class="panel-subtle panel-body stack-sm" @submit.prevent="handleBindListing">
              <strong style="font-size: 13px">
                <Link2 :size="14" style="vertical-align: -2px; margin-right: 4px" />
                1. 关联手动上架的闲鱼链接到具体草稿
              </strong>
              <div class="two-col">
                <div>
                  <label class="field-label">对应草稿版本</label>
                  <select v-model="bindForm.draft_id" class="select">
                    <option :value="0" disabled>请选择草稿</option>
                    <option v-for="d in drafts" :key="d.id" :value="d.id">
                      {{ d.model_name }} · {{ d.version_label }} ({{ d.title.slice(0, 14) }})
                    </option>
                  </select>
                </div>
                <div>
                  <label class="field-label">上架日期</label>
                  <input v-model="bindForm.published_at" type="date" class="input" required />
                </div>
              </div>
              <div>
                <label class="field-label">闲鱼商品链接</label>
                <input
                  v-model="bindForm.xianyu_url"
                  class="input"
                  required
                  placeholder="https://www.goofish.com/item?id=..."
                />
              </div>
              <button type="submit" class="btn btn-primary btn-sm">绑定上架链接</button>
            </form>

            <form class="panel-subtle panel-body stack-sm" @submit.prevent="handleSaveMetric">
              <strong style="font-size: 13px">2. 录入每日浏览、想要与有效咨询</strong>
              <div class="two-col">
                <div>
                  <label class="field-label">选择已上架链接</label>
                  <select v-model="metricForm.listing_id" class="select">
                    <option :value="0" disabled>请选择链接</option>
                    <option v-for="row in comparisons" :key="row.listing.id" :value="row.listing.id">
                      {{ row.listing.model_name }} · {{ row.listing.draft_version_snapshot }}
                    </option>
                  </select>
                </div>
                <div>
                  <label class="field-label">记录日期</label>
                  <input v-model="metricForm.record_date" type="date" class="input" required />
                </div>
              </div>
              <div class="three-col">
                <div>
                  <label class="field-label">浏览量（留空=未记）</label>
                  <input v-model="metricForm.views" type="number" min="0" class="input" placeholder="未记录" />
                </div>
                <div>
                  <label class="field-label">想要人数（留空=未记）</label>
                  <input v-model="metricForm.wants" type="number" min="0" class="input" placeholder="未记录" />
                </div>
                <div>
                  <label class="field-label">有效咨询（去重买家）</label>
                  <input
                    v-model="metricForm.valid_inquiries"
                    type="number"
                    min="0"
                    class="input"
                    placeholder="未记录"
                  />
                </div>
              </div>
              <button type="submit" class="btn btn-primary btn-sm">保存当日数据</button>
            </form>
          </div>

          <div class="table-wrap panel">
            <table class="data-table">
              <thead>
                <tr>
                  <th>模型与关联草稿</th>
                  <th>闲鱼链接与上架日</th>
                  <th class="num-col">7 天窗口进度</th>
                  <th class="num-col">前 7 天有效咨询</th>
                  <th class="num-col">前 7 天想要</th>
                  <th class="num-col">前 7 天浏览</th>
                  <th>每日记录明细</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in comparisons" :key="row.listing.id">
                  <td>
                    <div class="row-wrap">
                      <strong>{{ row.listing.model_name }}</strong>
                      <span class="badge badge-neutral">{{ row.listing.draft_version_snapshot }}</span>
                    </div>
                    <div class="muted-text">{{ row.listing.draft_title_snapshot }}</div>
                  </td>
                  <td>
                    <a :href="row.listing.xianyu_url" target="_blank" rel="noopener noreferrer">
                      打开闲鱼链接 <ExternalLink :size="12" />
                    </a>
                    <div class="muted-text">上架：{{ row.listing.published_at }}</div>
                  </td>
                  <td class="num-col">
                    <span>第 {{ row.elapsed_days_7d }}/7 天</span>
                    <div class="muted-text">已记 {{ row.recorded_days_7d }} 天</div>
                  </td>
                  <td class="num-col">
                    <MetricValue :value="row.valid_inquiries_7d" missing-label="未记录" />
                  </td>
                  <td class="num-col">
                    <MetricValue :value="row.wants_7d" missing-label="未记录" />
                  </td>
                  <td class="num-col">
                    <MetricValue :value="row.views_7d" missing-label="未记录" />
                  </td>
                  <td>
                    <div class="row-wrap">
                      <span
                        v-for="m in row.daily_metrics"
                        :key="m.id"
                        class="badge badge-neutral tabular"
                      >
                        D{{ m.day_index }}: 咨询
                        {{ m.valid_inquiries === null ? '未记' : m.valid_inquiries }}
                      </span>
                      <span v-if="!row.daily_metrics.length" class="muted-text">尚未录入</span>
                    </div>
                  </td>
                </tr>
                <tr v-if="!comparisons.length">
                  <td colspan="7" class="muted-text" style="text-align: center; padding: 20px">
                    暂无关联的线上链接，请先在上方绑定草稿与闲鱼商品链接。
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

@media (max-width: 1024px) {
  .draft-workspace,
  .two-col,
  .three-col {
    grid-template-columns: 1fr;
  }
}
</style>

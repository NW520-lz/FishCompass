<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { X, ExternalLink, History, ArrowRight } from 'lucide-vue-next';
import { useRouter } from 'vue-router';
import { api } from '@/api/client';
import {
  datasetLabel,
  fenToYuan,
  formatApiError,
  formatUtcDisplay,
  integrationLabel,
  summarizeEvidenceObservations,
} from '@/utils/format';
import type { CaptureRunV1, Dataset, ModelV1, ObservationV1 } from '@/types/api';
import MetricValue from '@/components/MetricValue.vue';

const props = defineProps<{
  modelId: string | null;
  runId: string | null;
  dataset: Dataset;
  model?: ModelV1 | null;
  run?: CaptureRunV1 | null;
}>();

const emit = defineEmits<{
  close: [];
}>();

const router = useRouter();
const loading = ref(false);
const loadingMore = ref(false);
const error = ref('');
const resolvedModel = ref<ModelV1 | null>(null);
const items = ref<ObservationV1[]>([]);
const nextCursor = ref<string | null>(null);
const expandedItemId = ref<string | null>(null);
const historyByItem = ref<Record<string, ObservationV1[]>>({});
const historyLoading = ref(false);

const activeModel = computed(() => props.model ?? resolvedModel.value);
const insights = computed(() => summarizeEvidenceObservations(items.value));

async function fetchDetail() {
  if (!props.modelId) {
    items.value = [];
    nextCursor.value = null;
    resolvedModel.value = null;
    error.value = '';
    return;
  }
  loading.value = true;
  error.value = '';
  expandedItemId.value = null;
  items.value = [];
  nextCursor.value = null;
  historyByItem.value = {};
  try {
    const modelPromise = props.model
      ? Promise.resolve(props.model)
      : api.getModelsV1().then((res) => res.items.find((m) => m.id === props.modelId) ?? null);
    const evidencePromise = api.getModelEvidenceV1(props.modelId, {
      run_id: props.runId || undefined,
      dataset: props.dataset,
      limit: 50,
    });
    const [foundModel, page] = await Promise.all([modelPromise, evidencePromise]);
    resolvedModel.value = foundModel;
    items.value = page.items;
    nextCursor.value = page.next_cursor;
  } catch (err) {
    error.value = formatApiError(err, '加载模型固定证据失败');
  } finally {
    loading.value = false;
  }
}

async function loadMore() {
  if (!props.modelId || !nextCursor.value || loadingMore.value) return;
  loadingMore.value = true;
  try {
    const page = await api.getModelEvidenceV1(props.modelId, {
      run_id: props.runId || undefined,
      dataset: props.dataset,
      limit: 50,
      cursor: nextCursor.value,
    });
    items.value = [...items.value, ...page.items];
    nextCursor.value = page.next_cursor;
  } catch (err) {
    error.value = formatApiError(err, '加载更多证据失败');
  } finally {
    loadingMore.value = false;
  }
}

watch(
  () => [props.modelId, props.runId, props.dataset],
  () => {
    void fetchDetail();
  },
  { immediate: true }
);

async function toggleHistory(obs: ObservationV1) {
  if (expandedItemId.value === obs.item_id) {
    expandedItemId.value = null;
    return;
  }
  expandedItemId.value = obs.item_id;
  if (!historyByItem.value[obs.item_id]) {
    historyLoading.value = true;
    try {
      const res = await api.getObservationsV1({
        item_id: obs.item_id,
        dataset: obs.dataset,
      });
      historyByItem.value[obs.item_id] = res.items;
    } catch (err) {
      error.value = formatApiError(err, '加载跨批次历史失败');
    } finally {
      historyLoading.value = false;
    }
  }
}

function goToDrafts(modelId: string) {
  emit('close');
  void router.push({ path: '/drafts', query: { modelId } });
}
</script>

<template>
  <div v-if="modelId !== null" class="drawer-backdrop" @click.self="emit('close')">
    <aside class="drawer-panel" role="dialog" aria-label="模型样本证据与竞品拆解">
      <div class="drawer-head">
        <div>
          <div class="row-wrap">
            <h2 class="drawer-title">{{ activeModel?.name || '加载中...' }}</h2>
            <span
              v-if="activeModel"
              class="badge"
              :class="activeModel.integration_status === 'connected' ? 'badge-success' : 'badge-neutral'"
            >
              {{
                activeModel.integration_status === 'connected'
                  ? `我方${integrationLabel(activeModel.integration_status)}`
                  : '未接入（观察中）'
              }}
            </span>
          </div>
          <p v-if="activeModel" class="drawer-sub">
            别名（识别用）：{{ activeModel.aliases.join(' / ') || '无' }} ｜ 搜索词（采样用）：{{
              activeModel.keywords.join(' / ') || '无'
            }}
          </p>
        </div>
        <button type="button" class="btn btn-ghost btn-sm" aria-label="关闭抽屉" @click="emit('close')">
          <X :size="16" />
        </button>
      </div>

      <div class="drawer-body">
        <div v-if="loading" class="panel-body">正在加载同行样本与拆解数据...</div>
        <div v-else-if="error && !items.length" class="banner banner-danger">{{ error }}</div>
        <template v-else>
          <div v-if="error" class="banner banner-danger">{{ error }}</div>

          <section class="panel-subtle panel-body stack-sm">
            <div class="row-wrap" style="justify-content: space-between">
              <strong style="font-size: 13px">同行关键词、价格带与数据完整度（已加载样本）</strong>
              <button
                v-if="modelId"
                type="button"
                class="btn btn-primary btn-sm"
                @click="goToDrafts(modelId)"
              >
                去生成 / 编辑上架草稿
                <ArrowRight :size="14" />
              </button>
            </div>
            <div class="row-wrap">
              <span class="meta-label">标题高频词：</span>
              <span v-for="kw in insights.topKeywords" :key="kw" class="badge badge-neutral">
                {{ kw }}
              </span>
              <span v-if="!insights.topKeywords.length" class="muted-text">暂无</span>
            </div>
            <div class="row-wrap" style="font-size: 12px">
              <span class="meta-label">缺失字段统计：</span>
              <span class="badge badge-neutral">缺卖家 {{ insights.missingSellerCount }}</span>
              <span class="badge badge-neutral">缺想要 {{ insights.missingWantCount }}</span>
              <span class="badge badge-neutral">缺标价 {{ insights.missingPriceCount }}</span>
            </div>
            <div class="price-band-grid">
              <div
                v-for="band in insights.priceBands"
                :key="band.band"
                class="band-cell"
              >
                <span class="band-name">{{ band.band }}</span>
                <strong class="tabular">{{ band.count }} 条</strong>
              </div>
            </div>
          </section>

          <section class="stack-sm">
            <div class="row-wrap" style="justify-content: space-between">
              <strong style="font-size: 13px">
                固定批次归类样本（已加载 {{ items.length }} 条，同一商品跨词仅计 1 次）
              </strong>
              <div class="row-wrap">
                <span
                  class="badge"
                  :class="props.dataset === 'demo' ? 'badge-demo' : 'badge-neutral'"
                >
                  {{ datasetLabel(props.dataset) }}
                </span>
                <span v-if="props.run" class="badge badge-neutral">
                  批次 #{{ props.run.id }} · {{ props.run.source_name }} ·
                  {{ formatUtcDisplay(props.run.observed_at) }}
                </span>
                <span v-else-if="props.runId" class="badge badge-neutral">
                  批次 #{{ props.runId }}
                </span>
              </div>
            </div>

            <div v-if="!items.length" class="empty-state">
              <h3>当前固定批次未匹配到样本</h3>
              <p>可到「模型与采集设置」补充别名，或导入/采集新的样本批次。</p>
            </div>

            <div v-else class="panel table-wrap">
              <table class="data-table">
                <thead>
                  <tr>
                    <th>商品与 ID</th>
                    <th>卖家</th>
                    <th class="num-col">标价</th>
                    <th class="num-col">想要人数</th>
                    <th class="num-col">浏览量</th>
                    <th>历史</th>
                  </tr>
                </thead>
                <tbody>
                  <template v-for="item in items" :key="item.id">
                    <tr>
                      <td>
                        <div class="sample-title-row">
                          <a
                            :href="item.listing_url"
                            target="_blank"
                            rel="noopener noreferrer"
                            class="sample-link"
                          >
                            {{ item.title }}
                            <ExternalLink :size="12" />
                          </a>
                          <span v-if="item.dataset === 'demo'" class="badge badge-demo">演示</span>
                        </div>
                        <div class="row-wrap" style="margin-top: 4px">
                          <span class="mono">{{ item.item_id }}</span>
                          <span class="badge badge-neutral">{{ item.source_name }}</span>
                        </div>
                      </td>
                      <td>
                        <span v-if="item.seller_id" class="mono">{{ item.seller_id }}</span>
                        <MetricValue v-else :value="null" missing-label="卖家缺失" />
                      </td>
                      <td class="num-col">
                        <MetricValue :value="fenToYuan(item.price_fen)" kind="price" />
                      </td>
                      <td class="num-col">
                        <MetricValue :value="item.want_count" kind="count" />
                      </td>
                      <td class="num-col">
                        <MetricValue :value="item.view_count" kind="count" />
                      </td>
                      <td>
                        <button
                          type="button"
                          class="btn btn-ghost btn-sm"
                          @click="toggleHistory(item)"
                        >
                          <History :size="14" />
                          {{ expandedItemId === item.item_id ? '收起' : '快照' }}
                        </button>
                      </td>
                    </tr>
                    <tr v-if="expandedItemId === item.item_id">
                      <td colspan="6" class="history-cell">
                        <div v-if="historyLoading && !historyByItem[item.item_id]">加载历史中...</div>
                        <div v-else class="stack-sm">
                          <strong style="font-size: 12px">
                            跨批次历史观察（{{ item.item_id }}）
                          </strong>
                          <div
                            v-for="snap in historyByItem[item.item_id] || []"
                            :key="snap.id"
                            class="history-row"
                          >
                            <span class="mono">{{ formatUtcDisplay(snap.observed_at) }}</span>
                            <span class="mono">批次 #{{ snap.run_id }}</span>
                            <span>标价：<MetricValue :value="fenToYuan(snap.price_fen)" kind="price" /></span>
                            <span>想要：<MetricValue :value="snap.want_count" /></span>
                            <span>浏览：<MetricValue :value="snap.view_count" /></span>
                            <span class="badge badge-neutral">{{ snap.source_name }}</span>
                            <span v-if="snap.description" class="muted-text">{{ snap.description }}</span>
                            <a
                              v-if="snap.cover_url"
                              :href="snap.cover_url"
                              target="_blank"
                              rel="noopener noreferrer"
                            >
                              封面
                            </a>
                            <a :href="snap.listing_url" target="_blank" rel="noopener noreferrer">
                              原链接
                            </a>
                          </div>
                        </div>
                      </td>
                    </tr>
                  </template>
                </tbody>
              </table>

              <div v-if="nextCursor" class="panel-body" style="border-top: 1px solid var(--border)">
                <button
                  type="button"
                  class="btn btn-sm"
                  :disabled="loadingMore"
                  @click="loadMore"
                >
                  {{ loadingMore ? '加载中...' : '加载更多证据' }}
                </button>
              </div>
            </div>
          </section>
        </template>
      </div>
    </aside>
  </div>
</template>

<style scoped>
.drawer-backdrop {
  position: fixed;
  inset: 0;
  background: oklch(0.18 0.01 110 / 0.35);
  z-index: var(--z-drawer-backdrop);
  display: flex;
  justify-content: flex-end;
}

.drawer-panel {
  width: min(860px, 95vw);
  height: 100%;
  background: var(--bg);
  border-left: 1px solid var(--border);
  z-index: var(--z-drawer);
  display: flex;
  flex-direction: column;
}

.drawer-head {
  padding: var(--space-4) var(--space-5);
  border-bottom: 1px solid var(--border);
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  background: var(--surface-subtle);
}

.drawer-title {
  margin: 0;
  font-size: 17px;
  font-weight: 650;
}

.drawer-sub {
  margin: 4px 0 0;
  font-size: 12.5px;
  color: var(--muted);
}

.drawer-body {
  padding: var(--space-5);
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-5);
}

.meta-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-secondary);
}

.muted-text {
  font-size: 12.5px;
  color: var(--muted);
}

.price-band-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: var(--space-2);
  margin-top: 4px;
}

.band-cell {
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 8px 10px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.band-name {
  font-size: 11.5px;
  color: var(--muted);
}

.sample-title-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.sample-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-weight: 550;
  color: var(--ink);
}

.history-cell {
  background: var(--surface);
  padding: 12px 16px;
}

.history-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 14px;
  font-size: 12.5px;
}
</style>

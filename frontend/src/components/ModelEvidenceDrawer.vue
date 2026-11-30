<script setup lang="ts">
import { ref, watch } from 'vue';
import { X, ExternalLink, History, ArrowRight } from 'lucide-vue-next';
import { useRouter } from 'vue-router';
import { api } from '@/api/client';
import type { ModelSamplesResponse, ProductObservation } from '@/types/api';
import MetricValue from '@/components/MetricValue.vue';

const props = defineProps<{
  modelId: number | null;
  runId?: number | null;
}>();

const emit = defineEmits<{
  close: [];
}>();

const router = useRouter();
const loading = ref(false);
const error = ref('');
const detail = ref<ModelSamplesResponse | null>(null);
const expandedItemId = ref<string | null>(null);
const historyByItem = ref<Record<string, ProductObservation[]>>({});
const historyLoading = ref(false);

async function fetchDetail() {
  if (!props.modelId) {
    detail.value = null;
    return;
  }
  loading.value = true;
  error.value = '';
  expandedItemId.value = null;
  try {
    detail.value = await api.getModelSamples(props.modelId, props.runId);
  } catch (err) {
    error.value = err instanceof Error ? err.message : '加载模型样本失败';
  } finally {
    loading.value = false;
  }
}

watch(
  () => [props.modelId, props.runId],
  () => {
    void fetchDetail();
  },
  { immediate: true }
);

async function toggleHistory(itemId: string) {
  if (expandedItemId.value === itemId) {
    expandedItemId.value = null;
    return;
  }
  expandedItemId.value = itemId;
  if (!historyByItem.value[itemId]) {
    historyLoading.value = true;
    try {
      historyByItem.value[itemId] = await api.getProductHistory(itemId);
    } finally {
      historyLoading.value = false;
    }
  }
}

function goToDrafts(modelId: number) {
  emit('close');
  void router.push({ path: '/drafts', query: { modelId: String(modelId) } });
}
</script>

<template>
  <div v-if="modelId !== null" class="drawer-backdrop" @click.self="emit('close')">
    <aside class="drawer-panel" role="dialog" aria-label="模型样本证据与竞品拆解">
      <div class="drawer-head">
        <div>
          <div class="row-wrap">
            <h2 class="drawer-title">{{ detail?.model.name || '加载中...' }}</h2>
            <span
              v-if="detail"
              class="badge"
              :class="detail.model.is_integrated ? 'badge-success' : 'badge-neutral'"
            >
              {{ detail.model.is_integrated ? '我方已接入' : '未接入（观察中）' }}
            </span>
          </div>
          <p v-if="detail" class="drawer-sub">
            别名：{{ detail.model.aliases.join(' / ') || '无' }} ｜ 监控词：{{
              detail.model.keywords.join(' / ') || '无'
            }}
          </p>
        </div>
        <button type="button" class="btn btn-ghost btn-sm" aria-label="关闭抽屉" @click="emit('close')">
          <X :size="16" />
        </button>
      </div>

      <div class="drawer-body">
        <div v-if="loading" class="panel-body">正在加载同行样本与拆解数据...</div>
        <div v-else-if="error" class="banner banner-danger">{{ error }}</div>
        <template v-else-if="detail">
          <section class="panel-subtle panel-body stack-sm">
            <div class="row-wrap" style="justify-content: space-between">
              <strong style="font-size: 13px">同行关键词、卖点与价格带（样本统计）</strong>
              <button
                type="button"
                class="btn btn-primary btn-sm"
                @click="goToDrafts(detail.model.id)"
              >
                去生成 / 编辑上架草稿
                <ArrowRight :size="14" />
              </button>
            </div>
            <div class="row-wrap">
              <span class="meta-label">高频词：</span>
              <span v-for="kw in detail.insights.top_keywords" :key="kw" class="badge badge-neutral">
                {{ kw }}
              </span>
              <span v-if="!detail.insights.top_keywords.length" class="muted-text">暂无</span>
            </div>
            <div class="row-wrap">
              <span class="meta-label">常见卖点：</span>
              <span
                v-for="sp in detail.insights.selling_points"
                :key="sp"
                class="badge badge-info"
              >
                {{ sp }}
              </span>
              <span v-if="!detail.insights.selling_points.length" class="muted-text">暂无明显卖点词</span>
            </div>
            <div class="price-band-grid">
              <div
                v-for="band in detail.insights.price_bands"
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
                去重匹配样本（共 {{ detail.samples.length }} 条，同一商品跨词仅计 1 次）
              </strong>
              <span v-if="detail.run" class="badge badge-neutral">
                批次 #{{ detail.run.id }} · {{ detail.run.source }}
              </span>
            </div>

            <div v-if="!detail.samples.length" class="empty-state">
              <h3>当前采集批次未匹配到样本</h3>
              <p>可到「模型与采集设置」补充别名/搜索词，或导入新样本。</p>
            </div>

            <div v-else class="panel table-wrap">
              <table class="data-table">
                <thead>
                  <tr>
                    <th>商品与匹配词</th>
                    <th>卖家</th>
                    <th class="num-col">标价</th>
                    <th class="num-col">想要人数</th>
                    <th class="num-col">浏览量</th>
                    <th>历史</th>
                  </tr>
                </thead>
                <tbody>
                  <template v-for="item in detail.samples" :key="item.item_id">
                    <tr>
                      <td>
                        <div class="sample-title-row">
                          <a :href="item.url" target="_blank" rel="noopener noreferrer" class="sample-link">
                            {{ item.title }}
                            <ExternalLink :size="12" />
                          </a>
                          <span v-if="item.is_demo" class="badge badge-demo">演示</span>
                        </div>
                        <div class="row-wrap" style="margin-top: 4px">
                          <span class="mono">{{ item.item_id }}</span>
                          <span
                            v-for="mk in item.matched_keywords"
                            :key="mk"
                            class="badge badge-neutral"
                          >
                            {{ mk }}
                          </span>
                        </div>
                      </td>
                      <td>
                        <span v-if="item.seller_id">
                          {{ item.seller_name || item.seller_id }}
                        </span>
                        <MetricValue v-else :value="null" missing-label="卖家缺失" />
                      </td>
                      <td class="num-col">
                        <MetricValue :value="item.price" kind="price" />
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
                          @click="toggleHistory(item.item_id)"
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
                          <strong style="font-size: 12px">历史观察快照（{{ item.item_id }}）</strong>
                          <div
                            v-for="snap in historyByItem[item.item_id] || []"
                            :key="snap.id"
                            class="history-row"
                          >
                            <span class="mono">{{ snap.observed_at.slice(0, 19).replace('T', ' ') }}</span>
                            <span>标价：<MetricValue :value="snap.price" kind="price" /></span>
                            <span>想要：<MetricValue :value="snap.want_count" /></span>
                            <span>浏览：<MetricValue :value="snap.view_count" /></span>
                            <span class="badge badge-neutral">{{ snap.source }}</span>
                          </div>
                        </div>
                      </td>
                    </tr>
                  </template>
                </tbody>
              </table>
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

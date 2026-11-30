<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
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
import { api } from '@/api/client';
import { useToast } from '@/composables/useToast';
import type { CollectionRun, OpportunityBoard } from '@/types/api';
import MetricValue from '@/components/MetricValue.vue';
import ModelEvidenceDrawer from '@/components/ModelEvidenceDrawer.vue';

const emit = defineEmits<{
  'status-changed': [];
}>();

const router = useRouter();
const { push } = useToast();

const loading = ref(true);
const actionBusy = ref(false);
const board = ref<OpportunityBoard | null>(null);
const runs = ref<CollectionRun[]>([]);
const selectedRunId = ref<number | null>(null);
const categoryFilter = ref('');
const integratedFilter = ref('');
const searchQuery = ref('');
const activeDrawerModelId = ref<number | null>(null);

const successRuns = computed(() => runs.value.filter((r) => r.status === 'success'));
const isCompletelyEmpty = computed(
  () =>
    !loading.value &&
    board.value !== null &&
    board.value.ranked.length === 0 &&
    board.value.observation_zone.length === 0 &&
    board.value.run === null
);

async function loadBoard() {
  loading.value = true;
  try {
    const [boardData, runsData] = await Promise.all([
      api.getOpportunities({
        run_id: selectedRunId.value,
        category: categoryFilter.value,
        integrated: integratedFilter.value,
        q: searchQuery.value,
      }),
      api.getCollectionRuns(20),
    ]);
    board.value = boardData;
    runs.value = runsData;
  } catch (err) {
    push(err instanceof Error ? err.message : '加载机会榜失败', 'error');
  } finally {
    loading.value = false;
  }
}

watch([selectedRunId, categoryFilter, integratedFilter], () => {
  void loadBoard();
});

onMounted(() => {
  void loadBoard();
});

async function handleLoadDemo() {
  actionBusy.value = true;
  try {
    const res = await api.loadDemo();
    push(res.message, 'success');
    selectedRunId.value = null;
    await loadBoard();
    emit('status-changed');
  } catch (err) {
    push(err instanceof Error ? err.message : '加载演示数据失败', 'error');
  } finally {
    actionBusy.value = false;
  }
}

async function handleQuickTrigger(fixtureName: string) {
  actionBusy.value = true;
  try {
    const res = await api.triggerCollection({ fixture_name: fixtureName });
    push(res.message, res.ok ? 'success' : 'error');
    selectedRunId.value = null;
    await loadBoard();
    emit('status-changed');
  } catch (err) {
    push(err instanceof Error ? err.message : '触发采集失败', 'error');
  } finally {
    actionBusy.value = false;
  }
}

function categoryLabel(cat: string): string {
  if (cat === 'llm') return '大模型';
  if (cat === 'video') return '视频生成';
  return '其他';
}
</script>

<template>
  <div class="stack-md">
    <header class="page-header">
      <div>
        <h1 class="page-title">机会榜</h1>
        <p class="page-subtitle">
          已接入与未接入模型同台排序：优先找<strong>已有需求且同行卖家较少</strong>的空档方向（以下指标均为当前样本统计）。
        </p>
      </div>
      <div class="row-wrap">
        <button
          type="button"
          class="btn"
          :disabled="actionBusy"
          @click="handleQuickTrigger('offline_day2.json')"
        >
          <RefreshCw :size="14" />
          拉取 Day 2 离线样本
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

    <!-- Status & freshness banners -->
    <div v-if="board?.status.latest_failed" class="banner banner-danger">
      <div class="row-wrap">
        <AlertTriangle :size="16" />
        <span>
          <strong>最近一次采集失败：</strong>{{ board.status.latest_failure_message }}（{{
            board.status.latest_failure_at?.slice(0, 19).replace('T', ' ')
          }}）。当前榜单仍保留最近一次成功样本。
        </span>
      </div>
      <RouterLink to="/models?tab=collection" class="btn btn-sm">查看运行日志</RouterLink>
    </div>

    <div
      v-else-if="board?.status.is_stale && board?.status.last_success_run"
      class="banner banner-warning"
    >
      <div class="row-wrap">
        <AlertTriangle :size="16" />
        <span><strong>数据过期提醒：</strong>{{ board.status.stale_reason }}</span>
      </div>
      <RouterLink to="/models?tab=collection" class="btn btn-sm">立即更新样本</RouterLink>
    </div>

    <div v-if="board?.run" class="banner banner-info">
      <div class="row-wrap">
        <Info :size="15" />
        <span>
          当前计算批次：<strong>#{{ board.run.id }}</strong> · {{ board.run.source }} ·
          {{ board.run.finished_at.slice(0, 19).replace('T', ' ') }}（去重 {{
            board.run.unique_items_count
          }} 件）
        </span>
        <span v-if="board.run.is_demo" class="badge badge-demo">演示 / 离线数据</span>
      </div>
      <span class="muted-inline">
        正式排名门槛：有效样本 ≥ {{ board.thresholds.min_valid_samples }} 且想要合计 ≥
        {{ board.thresholds.min_total_wants }}
      </span>
    </div>

    <!-- Empty state on fresh install -->
    <section v-if="isCompletelyEmpty" class="empty-state">
      <h3>工作台还没有模型与商品样本</h3>
      <p>
        你可以一键加载内置的 5 个 AI 模型与离线市场样本体验完整选品流程，或直接前往导入自己的 CSV / JSON 采集文件。
      </p>
      <div class="row-wrap" style="justify-content: center">
        <button type="button" class="btn btn-primary" :disabled="actionBusy" @click="handleLoadDemo">
          <Sparkles :size="15" />
          一键加载离线演示数据
        </button>
        <button type="button" class="btn" @click="router.push('/models?tab=collection')">
          <Database :size="15" />
          导入 CSV / JSON 样本
        </button>
      </div>
    </section>

    <template v-else-if="board">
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
              @keydown.enter="loadBoard"
            />
          </div>
          <select v-model="categoryFilter" class="select" aria-label="按类别筛选">
            <option value="">全部类别</option>
            <option value="llm">大模型</option>
            <option value="video">视频生成</option>
            <option value="other">其他</option>
          </select>
          <select v-model="integratedFilter" class="select" aria-label="按接入状态筛选">
            <option value="">全部接入状态</option>
            <option value="true">仅看我方已接入</option>
            <option value="false">仅看未接入（观察方向）</option>
          </select>
          <select v-model="selectedRunId" class="select" aria-label="选择样本批次">
            <option :value="null">最新完整成功批次</option>
            <option v-for="r in successRuns" :key="r.id" :value="r.id">
              批次 #{{ r.id }} · {{ r.finished_at.slice(0, 16).replace('T', ' ') }} ({{
                r.unique_items_count
              }}件)
            </option>
          </select>
          <button type="button" class="btn" @click="loadBoard">筛选</button>
        </div>
      </section>

      <!-- Formal Ranked Board -->
      <section class="panel">
        <div class="panel-header">
          <div class="row-wrap">
            <h2 class="panel-title">正式机会排名（{{ board.ranked.length }}）</h2>
            <span class="badge badge-neutral">排序：不同卖家数 ↑ → 平均想要数 ↓</span>
          </div>
          <span class="muted-inline">接入状态不影响市场排名，仅用于区分今天能否立即试卖</span>
        </div>

        <div v-if="!board.ranked.length" class="panel-body">
          <p class="muted-inline" style="margin: 0">
            当前筛选条件下暂无满足门槛的模型。请查看下方观察区，或先在「模型与采集设置」补充样本。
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
                <th class="num-col">有效 / 匹配样本</th>
                <th class="num-col">平均想要 / 合计</th>
                <th class="num-col">标价区间 / 中位（样本）</th>
                <th>同行高频词</th>
                <th>证据</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="entry in board.ranked" :key="entry.model_id">
                <td>
                  <span
                    class="badge tabular"
                    :class="entry.rank === 1 ? 'badge-accent-solid' : 'badge-primary-solid'"
                  >
                    #{{ entry.rank }}
                  </span>
                </td>
                <td>
                  <div class="row-wrap">
                    <strong>{{ entry.model_name }}</strong>
                    <span class="badge badge-neutral">{{ categoryLabel(entry.category) }}</span>
                    <span v-if="entry.has_demo_data" class="badge badge-demo">含演示样本</span>
                  </div>
                </td>
                <td>
                  <div class="row-wrap">
                    <span
                      class="badge"
                      :class="entry.is_integrated ? 'badge-success' : 'badge-neutral'"
                    >
                      {{ entry.is_integrated ? '已接入（可准备试卖）' : '未接入（市场观察）' }}
                    </span>
                    <span
                      v-if="entry.is_integrated && !entry.readiness_ready"
                      class="badge badge-warning"
                    >
                      待补交付信息
                    </span>
                  </div>
                </td>
                <td class="num-col">
                  <strong>{{ entry.unique_seller_count }}</strong>
                </td>
                <td class="num-col">
                  <span>{{ entry.valid_sample_count }} / {{ entry.total_matched_count }}</span>
                  <div
                    v-if="entry.missing_seller_count > 0 || entry.missing_want_count > 0"
                    class="missing-sub"
                  >
                    缺卖家 {{ entry.missing_seller_count }} · 缺想要 {{ entry.missing_want_count }}
                  </div>
                </td>
                <td class="num-col">
                  <MetricValue :value="entry.avg_want_count" kind="decimal" />
                  <span class="muted-inline">
                    / <MetricValue :value="entry.total_want_count" />
                  </span>
                </td>
                <td class="num-col">
                  <template v-if="entry.price_min !== null && entry.price_max !== null">
                    <span class="tabular">
                      ¥{{ entry.price_min }} – ¥{{ entry.price_max }}
                    </span>
                    <div class="missing-sub">中位 ¥{{ entry.price_median }}</div>
                  </template>
                  <MetricValue v-else :value="null" missing-label="缺标价" />
                </td>
                <td>
                  <div class="row-wrap">
                    <span
                      v-for="kw in entry.top_keywords.slice(0, 3)"
                      :key="kw"
                      class="badge badge-neutral"
                    >
                      {{ kw }}
                    </span>
                  </div>
                </td>
                <td>
                  <button
                    type="button"
                    class="btn btn-sm"
                    @click="activeDrawerModelId = entry.model_id"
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
            <h2 class="panel-title">观察区（{{ board.observation_zone.length }}）</h2>
            <span class="badge badge-warning">样本不足或存在缺失字段，暂不进正式排名</span>
          </div>
          <span class="muted-inline">避免把数据缺失或低样本误读为“市场没需求”</span>
        </div>

        <div v-if="!board.observation_zone.length" class="panel-body">
          <p class="muted-inline" style="margin: 0">当前所有监控模型均已达正式排名门槛。</p>
        </div>

        <div v-else class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>模型与接入状态</th>
                <th class="num-col">有效 / 匹配样本</th>
                <th class="num-col">卖家数（样本）</th>
                <th class="num-col">已知想要合计</th>
                <th>留在观察区原因与数据缺口</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="obs in board.observation_zone" :key="obs.model_id">
                <td>
                  <div class="row-wrap">
                    <strong>{{ obs.model_name }}</strong>
                    <span class="badge badge-neutral">{{ categoryLabel(obs.category) }}</span>
                    <span
                      class="badge"
                      :class="obs.is_integrated ? 'badge-success' : 'badge-neutral'"
                    >
                      {{ obs.is_integrated ? '已接入' : '未接入' }}
                    </span>
                  </div>
                </td>
                <td class="num-col">{{ obs.valid_sample_count }} / {{ obs.total_matched_count }}</td>
                <td class="num-col">{{ obs.unique_seller_count }}</td>
                <td class="num-col">
                  <MetricValue :value="obs.total_want_count" />
                </td>
                <td>
                  <div class="row-wrap">
                    <span v-for="r in obs.reasons" :key="r" class="badge badge-warning">
                      {{ r }}
                    </span>
                  </div>
                </td>
                <td>
                  <button
                    type="button"
                    class="btn btn-sm"
                    @click="activeDrawerModelId = obs.model_id"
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
      :run-id="board?.run?.id || selectedRunId"
      @close="activeDrawerModelId = null"
    />
  </div>
</template>

<style scoped>
.filter-grid {
  display: grid;
  grid-template-columns: minmax(220px, 1.4fr) repeat(3, minmax(150px, 1fr)) auto;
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

.missing-sub {
  font-size: 11px;
  color: var(--muted);
  margin-top: 2px;
}

@media (max-width: 1024px) {
  .filter-grid {
    grid-template-columns: 1fr 1fr;
  }
}
</style>

<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { RouterLink, RouterView, useRoute } from 'vue-router';
import { Compass, SlidersHorizontal, FileEdit, AlertTriangle, CheckCircle2, Clock } from 'lucide-vue-next';
import { api } from '@/api/client';
import { useToast } from '@/composables/useToast';
import type { CollectionStatus } from '@/types/api';

const route = useRoute();
const { toasts, dismiss } = useToast();
const status = ref<CollectionStatus | null>(null);

async function refreshGlobalStatus() {
  try {
    status.value = await api.getCollectionStatus();
  } catch {
    // Keep non-blocking
  }
}

onMounted(() => {
  void refreshGlobalStatus();
});
</script>

<template>
  <div class="app-shell">
    <aside class="sidebar">
      <div class="brand-block">
        <div class="brand-mark" aria-hidden="true">
          <Compass :size="20" />
        </div>
        <div>
          <div class="brand-name">FishCompass</div>
          <div class="brand-sub">闲鱼 AI 模型选品与测款</div>
        </div>
      </div>

      <nav class="nav-list" aria-label="主导航">
        <RouterLink to="/" class="nav-item" :class="{ active: route.path === '/' }">
          <Compass :size="16" />
          <span>机会榜</span>
        </RouterLink>
        <RouterLink to="/models" class="nav-item" :class="{ active: route.path === '/models' }">
          <SlidersHorizontal :size="16" />
          <span>模型与采集设置</span>
        </RouterLink>
        <RouterLink to="/drafts" class="nav-item" :class="{ active: route.path === '/drafts' }">
          <FileEdit :size="16" />
          <span>草稿与测款</span>
        </RouterLink>
      </nav>

      <RouterLink to="/models?tab=collection" class="sidebar-status">
        <div class="status-title-row">
          <AlertTriangle v-if="status?.latest_failed" :size="14" class="icon-danger" />
          <Clock v-else-if="status?.is_stale" :size="14" class="icon-warning" />
          <CheckCircle2 v-else :size="14" class="icon-success" />
          <strong>采集状态</strong>
        </div>
        <div v-if="status?.last_success_run" class="status-meta">
          <div>最近成功：{{ status.last_success_run.finished_at.slice(0, 16).replace('T', ' ') }}</div>
          <div class="row-wrap" style="margin-top: 4px">
            <span class="badge badge-neutral">#{{ status.last_success_run.id }}</span>
            <span v-if="status.last_success_run.is_demo" class="badge badge-demo">演示样本</span>
            <span v-if="status.latest_failed" class="badge badge-danger">最近尝试失败</span>
          </div>
        </div>
        <div v-else class="status-meta">尚无成功采集，点击导入或加载演示数据</div>
      </RouterLink>
    </aside>

    <main class="main-content">
      <RouterView @status-changed="refreshGlobalStatus" />
    </main>

    <div class="toast-stack" aria-live="polite">
      <div
        v-for="t in toasts"
        :key="t.id"
        class="toast-item"
        :class="`toast-${t.kind}`"
        @click="dismiss(t.id)"
      >
        {{ t.message }}
      </div>
    </div>
  </div>
</template>

<style scoped>
.app-shell {
  min-height: 100vh;
  display: grid;
  grid-template-columns: 232px minmax(0, 1fr);
}

.sidebar {
  background: var(--surface-subtle);
  border-right: 1px solid var(--border);
  padding: var(--space-4);
  display: flex;
  flex-direction: column;
  gap: var(--space-5);
  position: sticky;
  top: 0;
  height: 100vh;
}

.brand-block {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--border);
}

.brand-mark {
  width: 34px;
  height: 34px;
  border-radius: var(--radius-md);
  background: var(--primary);
  color: var(--on-primary);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.brand-name {
  font-size: 15px;
  font-weight: 700;
  color: var(--ink);
  letter-spacing: -0.01em;
}

.brand-sub {
  font-size: 11.5px;
  color: var(--muted);
}

.nav-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  flex: 1;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 12px;
  border-radius: var(--radius-md);
  color: var(--ink-secondary);
  font-weight: 550;
  font-size: 13.5px;
  text-decoration: none;
  transition: background-color 150ms ease, color 150ms ease;
}

.nav-item:hover {
  background: var(--surface-hover);
  color: var(--ink);
  text-decoration: none;
}

.nav-item.active {
  background: var(--primary);
  color: var(--on-primary);
}

.sidebar-status {
  display: block;
  padding: 10px 12px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border);
  background: var(--bg);
  color: var(--ink);
  text-decoration: none;
  font-size: 12px;
}

.sidebar-status:hover {
  border-color: var(--border-strong);
  text-decoration: none;
}

.status-title-row {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 4px;
}

.status-meta {
  color: var(--muted);
  line-height: 1.45;
}

.icon-success {
  color: var(--status-success);
}

.icon-warning {
  color: var(--status-warning);
}

.icon-danger {
  color: var(--status-danger);
}

.main-content {
  padding: var(--space-6);
  max-width: 1360px;
  width: 100%;
}

.toast-stack {
  position: fixed;
  right: var(--space-5);
  bottom: var(--space-5);
  z-index: var(--z-toast);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.toast-item {
  padding: 10px 14px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-strong);
  background: var(--ink);
  color: var(--bg);
  font-size: 13px;
  cursor: pointer;
  max-width: 380px;
}

.toast-success {
  background: var(--primary);
  border-color: var(--primary);
  color: var(--on-primary);
}

.toast-error {
  background: var(--status-danger);
  border-color: var(--status-danger);
  color: var(--on-primary);
}

@media (max-width: 960px) {
  .app-shell {
    grid-template-columns: 1fr;
  }

  .sidebar {
    position: static;
    height: auto;
    border-right: none;
    border-bottom: 1px solid var(--border);
  }

  .nav-list {
    flex-direction: row;
    flex-wrap: wrap;
  }

  .main-content {
    padding: var(--space-4);
  }
}
</style>

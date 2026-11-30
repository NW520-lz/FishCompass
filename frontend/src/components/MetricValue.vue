<script setup lang="ts">
const props = withDefaults(
  defineProps<{
    value: number | null | undefined;
    kind?: 'count' | 'price' | 'decimal';
    missingLabel?: string;
    prefix?: string;
  }>(),
  {
    kind: 'count',
    missingLabel: '缺失',
    prefix: '',
  }
);

function formatNumber(val: number): string {
  if (props.kind === 'price') {
    return `${props.prefix || '¥'}${val.toFixed(2).replace(/\.00$/, '')}`;
  }
  if (props.kind === 'decimal') {
    return `${props.prefix}${val.toFixed(1)}`;
  }
  return `${props.prefix}${val}`;
}
</script>

<template>
  <span v-if="value === null || value === undefined" class="metric-missing" :title="missingLabel">
    <span class="dash">—</span>
    <span class="missing-tag">{{ missingLabel }}</span>
  </span>
  <span v-else class="metric-present tabular" :class="{ 'is-zero': value === 0 }">
    {{ formatNumber(value) }}
  </span>
</template>

<style scoped>
.metric-missing {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--muted);
}

.dash {
  font-weight: 600;
}

.missing-tag {
  font-size: 11px;
  padding: 1px 5px;
  border-radius: var(--radius-sm);
  border: 1px dashed var(--border-strong);
  color: var(--muted);
  background: var(--surface);
}

.metric-present {
  font-weight: 550;
  color: var(--ink);
}

.metric-present.is-zero {
  color: var(--ink-secondary);
}
</style>

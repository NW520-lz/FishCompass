import { ApiError } from '@/api/client';
import type {
  CaptureRunV1,
  Dataset,
  IntegrationStatus,
  ModelV1,
  ObservationV1,
  OpportunityReasonCodeV1,
  V1Job,
} from '@/types/api';

const FILLER_TOKENS = new Set([
  '闲鱼',
  '全新',
  '支持',
  '提供',
  '代发',
  '链接',
  '拍前',
  '咨询',
]);

export function formatApiError(err: unknown, fallback: string): string {
  if (err instanceof ApiError && err.fields && Object.keys(err.fields).length) {
    const detail = Object.entries(err.fields)
      .map(([k, v]) => `${k}: ${String(v)}`)
      .join('；');
    return `${err.message}（${detail}）`;
  }
  return err instanceof Error ? err.message : fallback;
}

export function formatUtcDisplay(iso: string | null | undefined): string {
  if (!iso) return '—';
  return `${iso.slice(0, 19).replace('T', ' ')} UTC`;
}

export function fenToYuan(fen: number | null | undefined): number | null {
  return fen === null || fen === undefined ? null : fen / 100;
}

export function formatFenYuanText(fen: number): string {
  return `¥${(fen / 100).toFixed(2).replace(/\.00$/, '')}`;
}

export function categoryLabel(category: ModelV1['category'] | string): string {
  if (category === 'llm') return '大模型';
  if (category === 'video_generation' || category === 'video') return '视频生成';
  return '其他';
}

export function integrationLabel(status: IntegrationStatus): string {
  return status === 'connected' ? '已接入' : '未接入';
}

export function datasetLabel(dataset: Dataset): string {
  return dataset === 'market' ? '市场样本' : '演示数据';
}

export function runStatusMeta(status: CaptureRunV1['status']): { label: string; cls: string } {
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

export function jobStatusMeta(status: V1Job['status']): { label: string; cls: string } {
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

export function reasonCodeLabel(code: OpportunityReasonCodeV1): string {
  switch (code) {
    case 'no_batch':
      return '当前分区尚无完整批次';
    case 'no_match':
      return '当前批次未匹配到样本';
    case 'insufficient_samples':
      return '有效样本不足（需 ≥ 3 条含卖家与想要数）';
    case 'low_demand':
      return '有效样本想要人数合计不足（需 ≥ 5）';
  }
}

export interface EvidenceSummary {
  topKeywords: string[];
  priceBands: Array<{ band: string; count: number }>;
  missingSellerCount: number;
  missingWantCount: number;
  missingPriceCount: number;
}

export function summarizeEvidenceObservations(items: ObservationV1[]): EvidenceSummary {
  const tokenCounts = new Map<string, number>();
  const tokenRegex = /[A-Za-z0-9][A-Za-z0-9.+-]{1,24}|[\u4e00-\u9fff]{2,8}/g;

  let missingSellerCount = 0;
  let missingWantCount = 0;
  let missingPriceCount = 0;

  const priceBands = [
    { band: '≤ ¥10（引流/小额试用）', count: 0 },
    { band: '¥10 - ¥50（主力走量）', count: 0 },
    { band: '¥50 - ¥200（高客单套餐）', count: 0 },
    { band: '> ¥200（企业/定制交付）', count: 0 },
  ];

  for (const item of items) {
    if (item.seller_id === null) missingSellerCount += 1;
    if (item.want_count === null) missingWantCount += 1;
    if (item.price_fen === null) {
      missingPriceCount += 1;
    } else {
      const yuan = item.price_fen / 100;
      if (yuan <= 10) {
        priceBands[0].count += 1;
      } else if (yuan <= 50) {
        priceBands[1].count += 1;
      } else if (yuan <= 200) {
        priceBands[2].count += 1;
      } else {
        priceBands[3].count += 1;
      }
    }

    const matches = item.title.match(tokenRegex);
    if (matches) {
      for (const token of matches) {
        if (FILLER_TOKENS.has(token.toLowerCase())) continue;
        tokenCounts.set(token, (tokenCounts.get(token) ?? 0) + 1);
      }
    }
  }

  const topKeywords = Array.from(tokenCounts.entries())
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, 8)
    .map(([term]) => term);

  return {
    topKeywords,
    priceBands,
    missingSellerCount,
    missingWantCount,
    missingPriceCount,
  };
}

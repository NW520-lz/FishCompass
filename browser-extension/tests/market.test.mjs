import test from 'node:test';
import assert from 'node:assert/strict';

import {
  EXPLORE_SETTINGS,
  EXPLORE_STATUS,
  DEFAULT_EXPLORE_SEEDS,
  normalizeExploreSettings,
  buildExploreTargets,
  marketPageUrl,
} from '../market.mjs';

test('explore storage keys and default seeds are defined cleanly', () => {
  assert.equal(EXPLORE_SETTINGS, 'exploreSettings');
  assert.equal(EXPLORE_STATUS, 'exploreStatus');
  assert.ok(Array.isArray(DEFAULT_EXPLORE_SEEDS));
  assert.ok(DEFAULT_EXPLORE_SEEDS.length >= 4);
  for (const seed of DEFAULT_EXPLORE_SEEDS) {
    assert.equal(typeof seed.keyword, 'string');
    assert.ok(seed.keyword.trim().length > 0);
    assert.ok(['model', 'business_model', 'snowball'].includes(seed.category));
  }
});

test('normalizeExploreSettings applies defaults, validates mode, and clamps maxKeywords to 1..20', () => {
  assert.deepEqual(normalizeExploreSettings(), {
    enabled: false,
    mode: 'all',
    maxKeywords: 6,
  });

  assert.deepEqual(normalizeExploreSettings(null), {
    enabled: false,
    mode: 'all',
    maxKeywords: 6,
  });

  assert.deepEqual(
    normalizeExploreSettings({ enabled: true, mode: 'models', maxKeywords: 10 }),
    { enabled: true, mode: 'models', maxKeywords: 10 }
  );

  assert.deepEqual(
    normalizeExploreSettings({ enabled: 1, mode: 'business_models', maxKeywords: '4' }),
    { enabled: true, mode: 'business_models', maxKeywords: 4 }
  );

  assert.deepEqual(
    normalizeExploreSettings({ enabled: false, mode: 'invalid-mode', maxKeywords: 99 }),
    { enabled: false, mode: 'all', maxKeywords: 20 }
  );

  assert.deepEqual(
    normalizeExploreSettings({ enabled: false, mode: 'all', maxKeywords: 0 }),
    { enabled: false, mode: 'all', maxKeywords: 1 }
  );

  assert.deepEqual(
    normalizeExploreSettings({ enabled: false, mode: 'all', maxKeywords: 'abc' }),
    { enabled: false, mode: 'all', maxKeywords: 6 }
  );
});

test('buildExploreTargets normalizes, deduplicates case-insensitively, filters invalid entries, and builds search URLs', () => {
  const planKeywords = [
    { keyword: '  DeepSeek   教程 ', category: 'business_model', reason: '热门卖课方向' },
    { keyword: 'deepseek 教程', category: 'model', reason: '重复项应去重' },
    { keyword: '可灵 视频生成', category: 'model', reason: '未监控视频模型' },
    '  ComfyUI 部署  ',
    { keyword: '   ', category: 'model', reason: '空白跳过' },
    { keyword: 'x'.repeat(101), category: 'snowball', reason: '超长跳过' },
    null,
  ];

  const targets = buildExploreTargets(planKeywords);
  assert.equal(targets.length, 3);

  assert.deepEqual(targets[0], {
    keyword: 'DeepSeek 教程',
    category: 'business_model',
    reason: '热门卖课方向',
    url: marketPageUrl({ kind: 'search', key: 'DeepSeek 教程' }),
  });

  assert.deepEqual(targets[1], {
    keyword: '可灵 视频生成',
    category: 'model',
    reason: '未监控视频模型',
    url: marketPageUrl({ kind: 'search', key: '可灵 视频生成' }),
  });

  assert.deepEqual(targets[2], {
    keyword: 'ComfyUI 部署',
    category: 'model',
    reason: '',
    url: marketPageUrl({ kind: 'search', key: 'ComfyUI 部署' }),
  });

  assert.deepEqual(buildExploreTargets([]), []);
  assert.deepEqual(buildExploreTargets(null), []);
});

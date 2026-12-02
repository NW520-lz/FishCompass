import test from 'node:test';
import assert from 'node:assert/strict';

import {
  DEFAULT_API_BASE,
  normalizeApiBase,
  isSupportedXianyuTabUrl,
  dateInTimezone,
  computeTrialContext,
  detectMetricRegressions,
  parseOptionalMetricInput,
  buildDailyResultPayload,
  matchListItemsToPublications,
  createWorkbenchClient,
} from '../workbench.mjs';

test('DEFAULT_API_BASE points to local FishCompass default port', () => {
  assert.equal(DEFAULT_API_BASE, 'http://127.0.0.1:8000');
});

test('normalizeApiBase accepts local 127.0.0.1 and localhost origins and strips trailing slashes', () => {
  assert.equal(normalizeApiBase('http://127.0.0.1:8000'), 'http://127.0.0.1:8000');
  assert.equal(normalizeApiBase('http://127.0.0.1:8000/'), 'http://127.0.0.1:8000');
  assert.equal(normalizeApiBase('  http://localhost:8001///  '), 'http://localhost:8001');
  assert.equal(normalizeApiBase('http://LOCALHOST'), 'http://localhost');
  assert.equal(normalizeApiBase('http://127.0.0.1'), 'http://127.0.0.1');
});

test('normalizeApiBase rejects non-local, non-http, path, query, credential, and invalid URLs', () => {
  const invalidCases = [
    '',
    '   ',
    null,
    undefined,
    'not-a-url',
    'https://127.0.0.1:8000',
    'https://localhost:8000',
    'http://example.com:8000',
    'http://192.168.1.10:8000',
    'http://0.0.0.0:8000',
    'http://127.0.0.1.evil.com:8000',
    'http://127.0.0.1:8000/api',
    'http://127.0.0.1:8000/?foo=1',
    'http://127.0.0.1:8000/#hash',
    'http://user:pass@127.0.0.1:8000',
    'javascript:alert(1)',
  ];

  for (const input of invalidCases) {
    assert.throws(
      () => normalizeApiBase(input),
      (err) => err instanceof Error && /127\.0\.0\.1|localhost|本机|地址/.test(err.message),
      `Expected normalizeApiBase(${JSON.stringify(input)}) to throw friendly Chinese Error`
    );
  }
});

test('isSupportedXianyuTabUrl identifies supported detail and my_listings pages', () => {
  assert.deepEqual(
    isSupportedXianyuTabUrl('https://www.goofish.com/item?id=123456789'),
    { ok: true, pageTypeHint: 'detail' }
  );
  assert.deepEqual(
    isSupportedXianyuTabUrl('https://goofish.com/item/?itemId=987654'),
    { ok: true, pageTypeHint: 'detail' }
  );
  assert.deepEqual(
    isSupportedXianyuTabUrl('https://m.goofish.com/item?id=42'),
    { ok: true, pageTypeHint: 'detail' }
  );
  assert.deepEqual(
    isSupportedXianyuTabUrl('https://2.taobao.com/item.htm?id=123456'),
    { ok: true, pageTypeHint: 'detail' }
  );
  assert.deepEqual(
    isSupportedXianyuTabUrl('https://www.goofish.com/personal'),
    { ok: true, pageTypeHint: 'my_listings' }
  );
  assert.deepEqual(
    isSupportedXianyuTabUrl('https://www.goofish.com/personal?tab=publish'),
    { ok: true, pageTypeHint: 'my_listings' }
  );
  assert.deepEqual(
    isSupportedXianyuTabUrl('https://goofish.com/my-publish'),
    { ok: true, pageTypeHint: 'my_listings' }
  );
  assert.deepEqual(
    isSupportedXianyuTabUrl('https://m.goofish.com/seller/items'),
    { ok: true, pageTypeHint: 'my_listings' }
  );
  assert.deepEqual(
    isSupportedXianyuTabUrl('https://www.goofish.com/publish'),
    { ok: true, pageTypeHint: 'my_listings' }
  );
  assert.deepEqual(isSupportedXianyuTabUrl('https://www.goofish.com/search?q=deepseek'),
    { ok: true, pageTypeHint: 'search_results' });
  assert.deepEqual(isSupportedXianyuTabUrl('https://www.goofish.com/personal?userId=shop_9'),
    { ok: true, pageTypeHint: 'seller_listings' });
});

test('isSupportedXianyuTabUrl rejects browser internal, non-goofish, and unsupported Xianyu paths with Chinese guidance', () => {
  const unsupportedCases = [
    '',
    null,
    'edge://settings/profiles',
    'chrome://extensions',
    'about:blank',
    'https://www.baidu.com/',
    'https://www.goofish.com/',
    'https://www.goofish.com/im',
    'https://2.taobao.com/personal',
  ];

  for (const rawUrl of unsupportedCases) {
    const result = isSupportedXianyuTabUrl(rawUrl);
    assert.equal(result.ok, false, `Expected ${JSON.stringify(rawUrl)} to be unsupported`);
    assert.equal(typeof result.error, 'string');
    assert.match(result.error, /商品详情页|我的发布/);
  }
});

test('dateInTimezone formats YYYY-MM-DD in Asia/Shanghai by default and respects custom timezones', () => {
  // 2026-04-01T18:30:00Z is 2026-04-02 in Asia/Shanghai (+08:00), still 2026-04-01 in UTC and America/New_York
  const instant = new Date('2026-04-01T18:30:00Z');
  assert.equal(dateInTimezone(undefined, instant), '2026-04-02');
  assert.equal(dateInTimezone(null, instant), '2026-04-02');
  assert.equal(dateInTimezone('', instant), '2026-04-02');
  assert.equal(dateInTimezone('Asia/Shanghai', instant), '2026-04-02');
  assert.equal(dateInTimezone('UTC', instant), '2026-04-01');
  assert.equal(dateInTimezone('America/New_York', instant), '2026-04-01');
});

test('computeTrialContext handles dayIndex boundaries 0, 1, 7, 8 and selects today & latest previous records', () => {
  const publication = { id: 'pub-1', published_date: '2026-04-01', timezone: 'Asia/Shanghai' };
  const dailyResults = {
    publication_id: 'pub-1',
    published_date: '2026-04-01',
    timezone: 'Asia/Shanghai',
    items: [
      { publication_id: 'pub-1', date: '2026-04-01', views: 50, wants: 3, new_qualified_buyers: 1 },
      { publication_id: 'pub-1', date: '2026-04-02', views: null, wants: null, new_qualified_buyers: 2 },
      { publication_id: 'pub-1', date: '2026-04-03', views: 120, wants: 7, new_qualified_buyers: null },
      { publication_id: 'pub-1', date: '2026-04-07', views: 260, wants: 15, new_qualified_buyers: 4 },
    ],
  };

  // dayIndex = 0 (before publish)
  const day0 = computeTrialContext(publication, dailyResults, '2026-03-31');
  assert.equal(day0.dayIndex, 0);
  assert.equal(day0.inWindow, false);
  assert.equal(day0.isBeforePublish, true);
  assert.equal(day0.windowLabel, '上架日期晚于今日');
  assert.equal(day0.todayRecord, null);
  assert.equal(day0.latestPreviousRecord, null);

  // dayIndex = 1 (publish day)
  const day1 = computeTrialContext(publication, dailyResults, '2026-04-01');
  assert.equal(day1.dayIndex, 1);
  assert.equal(day1.inWindow, true);
  assert.equal(day1.isBeforePublish, false);
  assert.equal(day1.windowLabel, '7天测款 第 1/7 天');
  assert.equal(day1.todayRecord?.date, '2026-04-01');
  assert.equal(day1.latestPreviousRecord, null);

  // dayIndex = 3 (skips 2026-04-02 which has null views and null wants)
  const day3 = computeTrialContext(publication, dailyResults, '2026-04-03');
  assert.equal(day3.dayIndex, 3);
  assert.equal(day3.inWindow, true);
  assert.equal(day3.windowLabel, '7天测款 第 3/7 天');
  assert.equal(day3.todayRecord?.date, '2026-04-03');
  assert.equal(day3.latestPreviousRecord?.date, '2026-04-01');

  // dayIndex = 7 (last day of 7-day window)
  const day7 = computeTrialContext(publication, dailyResults, '2026-04-07');
  assert.equal(day7.dayIndex, 7);
  assert.equal(day7.inWindow, true);
  assert.equal(day7.isBeforePublish, false);
  assert.equal(day7.windowLabel, '7天测款 第 7/7 天');
  assert.equal(day7.todayRecord?.date, '2026-04-07');
  assert.equal(day7.latestPreviousRecord?.date, '2026-04-03');

  // dayIndex = 8 (outside 7-day window)
  const day8 = computeTrialContext(publication, dailyResults, '2026-04-08');
  assert.equal(day8.dayIndex, 8);
  assert.equal(day8.inWindow, false);
  assert.equal(day8.isBeforePublish, false);
  assert.equal(day8.windowLabel, '已超出7天测款期（第 8 天）');
  assert.equal(day8.todayRecord, null);
  assert.equal(day8.latestPreviousRecord?.date, '2026-04-07');
});

test('computeTrialContext preserves 0-valued previous record as a valid baseline', () => {
  const publication = { id: 'pub-2', published_date: '2026-04-01' };
  const records = [
    { publication_id: 'pub-2', date: '2026-04-01', views: 0, wants: null, new_qualified_buyers: null },
  ];
  const ctx = computeTrialContext(publication, records, '2026-04-02');
  assert.equal(ctx.dayIndex, 2);
  assert.deepEqual(ctx.latestPreviousRecord, records[0]);
});

test('detectMetricRegressions warns when non-null incoming views or wants drop below baseline', () => {
  const baseline = { date: '2026-04-02', views: 100, wants: 10 };

  // Both regress
  const both = detectMetricRegressions({ views: 80, wants: 5 }, baseline);
  assert.equal(both.length, 2);
  assert.match(both[0], /浏览量/);
  assert.match(both[0], /80/);
  assert.match(both[0], /100/);
  assert.match(both[1], /想要数/);
  assert.match(both[1], /5/);
  assert.match(both[1], /10/);

  // Explicit 0 regresses against positive baseline
  const zeroDrop = detectMetricRegressions({ views: 0, wants: 10 }, baseline);
  assert.equal(zeroDrop.length, 1);
  assert.match(zeroDrop[0], /浏览量/);

  // Equal or higher -> no warning
  assert.deepEqual(detectMetricRegressions({ views: 100, wants: 10 }, baseline), []);
  assert.deepEqual(detectMetricRegressions({ views: 120, wants: 12 }, baseline), []);

  // Null incoming or null baseline -> no warning
  assert.deepEqual(detectMetricRegressions({ views: null, wants: null }, baseline), []);
  assert.deepEqual(detectMetricRegressions({ views: '', wants: undefined }, baseline), []);
  assert.deepEqual(detectMetricRegressions({ views: 0, wants: 0 }, { views: null, wants: null }), []);
  assert.deepEqual(detectMetricRegressions({ views: 0, wants: 0 }, null), []);
});

test('parseOptionalMetricInput handles empty/null, 0, positive integers, and rejects invalid inputs', () => {
  assert.equal(parseOptionalMetricInput(null), null);
  assert.equal(parseOptionalMetricInput(undefined), null);
  assert.equal(parseOptionalMetricInput(''), null);
  assert.equal(parseOptionalMetricInput('   '), null);
  assert.equal(parseOptionalMetricInput(0), 0);
  assert.ok(Object.is(parseOptionalMetricInput(-0), 0));
  assert.equal(parseOptionalMetricInput('0'), 0);
  assert.equal(parseOptionalMetricInput(' 0042 '), 42);
  assert.equal(parseOptionalMetricInput(128), 128);

  const invalidInputs = [-1, '-1', '-0.5', 1.5, '1.5', NaN, Infinity, -Infinity, 'abc', '12px', true, {}];
  for (const value of invalidInputs) {
    assert.throws(
      () => parseOptionalMetricInput(value),
      (err) => err instanceof Error && /非负整数|负数/.test(err.message),
      `Expected parseOptionalMetricInput(${String(value)}) to throw`
    );
  }
});

test('buildDailyResultPayload preserves explicit 0, allows null, and keeps existing new_qualified_buyers when omitted', () => {
  const existing = { views: 80, wants: 5, new_qualified_buyers: 3 };

  // Keeps existing new_qualified_buyers when undefined
  assert.deepEqual(
    buildDailyResultPayload({ views: 100, wants: 8 }, existing),
    { views: 100, wants: 8, new_qualified_buyers: 3 }
  );

  // Preserves explicit 0 across all fields
  assert.deepEqual(
    buildDailyResultPayload({ views: 0, wants: 0, new_qualified_buyers: 0 }, existing),
    { views: 0, wants: 0, new_qualified_buyers: 0 }
  );

  // Allows explicit null to clear values
  assert.deepEqual(
    buildDailyResultPayload({ views: null, wants: null, new_qualified_buyers: null }, existing),
    { views: null, wants: null, new_qualified_buyers: null }
  );

  // Handles missing existingToday
  assert.deepEqual(
    buildDailyResultPayload({ views: 50, wants: null }, null),
    { views: 50, wants: null, new_qualified_buyers: null }
  );

  // Preserves existing 0 new_qualified_buyers when omitted
  assert.deepEqual(
    buildDailyResultPayload({ views: 50, wants: 2 }, { views: 40, wants: 1, new_qualified_buyers: 0 }),
    { views: 50, wants: 2, new_qualified_buyers: 0 }
  );
});

test('matchListItemsToPublications splits extracted items into matched and unmatched by item_id', () => {
  const extracted = [
    { item_id: '1001', title: 'Item A', views: 50, wants: 3 },
    { item_id: '1002', title: 'Item B', views: 20, wants: 1 },
    { item_id: '1003', title: 'Item C', views: 0, wants: 0 },
  ];
  const publications = [
    { id: 'pub-a', item_id: '1001', model_name: 'DeepSeek' },
    { id: 'pub-c', item_id: '1003', model_name: 'Kling' },
    { id: 'pub-legacy', item_id: null, model_name: 'Legacy' },
  ];

  const result = matchListItemsToPublications(extracted, publications);
  assert.equal(result.matched.length, 2);
  assert.equal(result.matched[0].extracted.item_id, '1001');
  assert.equal(result.matched[0].publication.id, 'pub-a');
  assert.equal(result.matched[1].extracted.item_id, '1003');
  assert.equal(result.matched[1].publication.id, 'pub-c');
  assert.deepEqual(result.unmatched, [extracted[1]]);
});

test('createWorkbenchClient calls all backend v1 endpoints with credentials omit and exact payloads', async () => {
  const calls = [];
  const mockFetch = async (url, init) => {
    calls.push({ url, init });
    return {
      ok: true,
      status: 200,
      async json() {
        return { ok: true, url };
      },
    };
  };

  const client = createWorkbenchClient('http://127.0.0.1:8000/', mockFetch);
  assert.equal(client.apiBase, 'http://127.0.0.1:8000');

  await client.listPublications();
  await client.getDailyResults('pub-1');
  await client.upsertDailyResult('pub-1', '2026-04-02', { views: 120, wants: 0, new_qualified_buyers: null });
  await client.listModels();
  await client.listModelDrafts('model-1');
  await client.registerPublication({
    draft_revision_id: 'rev-abc',
    listing_url: 'https://www.goofish.com/item?id=12345',
    published_at: '2026-04-02T08:00:00.000Z',
  });

  assert.equal(calls.length, 6);

  assert.equal(calls[0].url, 'http://127.0.0.1:8000/api/v1/publications');
  assert.equal(calls[0].init.credentials, 'omit');

  assert.equal(calls[1].url, 'http://127.0.0.1:8000/api/v1/publications/pub-1/daily-results');
  assert.equal(calls[1].init.credentials, 'omit');

  assert.equal(calls[2].url, 'http://127.0.0.1:8000/api/v1/publications/pub-1/daily-results/2026-04-02');
  assert.equal(calls[2].init.method, 'PUT');
  assert.equal(calls[2].init.credentials, 'omit');
  assert.equal(calls[2].init.headers['Content-Type'], 'application/json');
  assert.deepEqual(JSON.parse(calls[2].init.body), { views: 120, wants: 0, new_qualified_buyers: null });

  assert.equal(calls[3].url, 'http://127.0.0.1:8000/api/v1/models');
  assert.equal(calls[4].url, 'http://127.0.0.1:8000/api/v1/models/model-1/drafts');

  assert.equal(calls[5].url, 'http://127.0.0.1:8000/api/v1/publications');
  assert.equal(calls[5].init.method, 'POST');
  assert.equal(calls[5].init.headers['Content-Type'], 'application/json');
  assert.deepEqual(JSON.parse(calls[5].init.body), {
    draft_revision_id: 'rev-abc',
    listing_url: 'https://www.goofish.com/item?id=12345',
    published_at: '2026-04-02T08:00:00.000Z',
  });
});

test('createWorkbenchClient handles network failures and structured 422/409 backend errors cleanly', async () => {
  // Network failure
  const offlineClient = createWorkbenchClient('http://localhost:8001', async () => {
    throw new TypeError('Failed to fetch');
  });
  await assert.rejects(
    () => offlineClient.listPublications(),
    (err) => {
      assert.equal(
        err.message,
        '无法连接本机 FishCompass（http://localhost:8001），请确认已运行 start-windows.ps1 启动服务。'
      );
      return true;
    }
  );

  // 422 structured validation error with field details
  const client422 = createWorkbenchClient(DEFAULT_API_BASE, async () => ({
    ok: false,
    status: 422,
    async json() {
      return {
        error: {
          code: 'validation_error',
          message: '请检查请求字段',
          fields: { date: '记录日期不能早于上架日期' },
        },
      };
    },
  }));
  await assert.rejects(
    () => client422.upsertDailyResult('pub-1', '2026-03-30', { views: 10, wants: 1, new_qualified_buyers: null }),
    (err) => {
      assert.equal(err.status, 422);
      assert.equal(err.code, 'validation_error');
      assert.deepEqual(err.fields, { date: '记录日期不能早于上架日期' });
      assert.match(err.message, /请检查请求字段/);
      assert.match(err.message, /记录日期不能早于上架日期/);
      return true;
    }
  );

  // 409 conflict error without field details
  const client409 = createWorkbenchClient(DEFAULT_API_BASE, async () => ({
    ok: false,
    status: 409,
    async json() {
      return {
        error: {
          code: 'publication_item_conflict',
          message: '这个闲鱼商品已经登记',
          fields: {},
        },
      };
    },
  }));
  await assert.rejects(
    () =>
      client409.registerPublication({
        draft_revision_id: 'rev-1',
        listing_url: 'https://www.goofish.com/item?id=123',
        published_at: '2026-04-02T08:00:00.000Z',
      }),
    (err) => {
      assert.equal(err.status, 409);
      assert.equal(err.code, 'publication_item_conflict');
      assert.equal(err.message, '这个闲鱼商品已经登记');
      return true;
    }
  );

  // Non-JSON 502 error response fallback
  const client502 = createWorkbenchClient(DEFAULT_API_BASE, async () => ({
    ok: false,
    status: 502,
    async json() {
      throw new SyntaxError('Unexpected token <');
    },
  }));
  await assert.rejects(
    () => client502.listModels(),
    (err) => {
      assert.equal(err.status, 502);
      assert.equal(err.message, '本机工作台请求失败 (502)');
      return true;
    }
  );
});

test('createWorkbenchClient calls Stage 3 opportunity discovery and createModel endpoints with exact payloads', async () => {
  const calls = [];
  const mockFetch = async (url, init) => {
    calls.push({ url, init });
    return {
      ok: true,
      status: 200,
      async json() {
        return { ok: true, url };
      },
    };
  };

  const client = createWorkbenchClient(DEFAULT_API_BASE, mockFetch);

  await client.opportunityDiscovery();
  await client.opportunityDiscovery(14);
  await client.explorePlan();
  await client.explorePlan({ mode: 'business_models', max_keywords: 6, exclude_recent_hours: 12 });
  await client.discoveryAiBrief();
  await client.discoveryAiBrief({ days: 14, use_ai: false });
  await client.createModel({
    name: 'Kling 可灵',
    category: 'video_generation',
    aliases: ['可灵', 'kling'],
    keywords: ['可灵 视频生成'],
    monitoring_enabled: true,
    integration_status: 'not_connected',
  });

  assert.equal(calls.length, 7);

  assert.equal(calls[0].url, 'http://127.0.0.1:8000/api/v1/opportunity-discovery?days=7');
  assert.equal(calls[0].init.credentials, 'omit');

  assert.equal(calls[1].url, 'http://127.0.0.1:8000/api/v1/opportunity-discovery?days=14');

  assert.equal(calls[2].url, 'http://127.0.0.1:8000/api/v1/opportunity-discovery/explore-plan');
  assert.equal(calls[2].init.method, 'POST');
  assert.equal(calls[2].init.credentials, 'omit');
  assert.equal(calls[2].init.headers['Content-Type'], 'application/json');
  assert.deepEqual(JSON.parse(calls[2].init.body), {
    mode: 'all',
    max_keywords: 8,
    exclude_recent_hours: 6,
  });

  assert.equal(calls[3].url, 'http://127.0.0.1:8000/api/v1/opportunity-discovery/explore-plan');
  assert.deepEqual(JSON.parse(calls[3].init.body), {
    mode: 'business_models',
    max_keywords: 6,
    exclude_recent_hours: 12,
  });

  assert.equal(calls[4].url, 'http://127.0.0.1:8000/api/v1/opportunity-discovery/ai-brief');
  assert.equal(calls[4].init.method, 'POST');
  assert.deepEqual(JSON.parse(calls[4].init.body), { days: 7, use_ai: true });

  assert.equal(calls[5].url, 'http://127.0.0.1:8000/api/v1/opportunity-discovery/ai-brief');
  assert.deepEqual(JSON.parse(calls[5].init.body), { days: 14, use_ai: false });

  assert.equal(calls[6].url, 'http://127.0.0.1:8000/api/v1/models');
  assert.equal(calls[6].init.method, 'POST');
  assert.equal(calls[6].init.credentials, 'omit');
  assert.equal(calls[6].init.headers['Content-Type'], 'application/json');
  assert.deepEqual(JSON.parse(calls[6].init.body), {
    name: 'Kling 可灵',
    category: 'video_generation',
    aliases: ['可灵', 'kling'],
    keywords: ['可灵 视频生成'],
    monitoring_enabled: true,
    integration_status: 'not_connected',
  });
});

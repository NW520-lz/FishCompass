import assert from 'node:assert/strict';
import test from 'node:test';

import { extractVisibleListing, extractVisiblePage } from '../extract.mjs';
import { detailQueue } from '../market.mjs';

const BLOCK_TAGS = new Set([
  'DIV', 'SECTION', 'ARTICLE', 'MAIN', 'HEADER', 'FOOTER', 'NAV',
  'UL', 'OL', 'LI', 'P', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'TR', 'BODY',
]);

function el(tag, attrs = {}, children = []) {
  const {
    id = '',
    className = '',
    href = undefined,
    style = {},
    dataset = {},
    hidden = false,
    innerText: explicitInnerText,
    ...restAttrs
  } = attrs;

  const attrMap = { ...restAttrs };
  if (id) attrMap.id = id;
  if (className) attrMap.class = className;
  if (href !== undefined) attrMap.href = href;
  for (const [k, v] of Object.entries(dataset)) {
    const kebab = k.replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`);
    attrMap[`data-${kebab}`] = String(v);
  }

  const node = {
    tagName: tag.toUpperCase(),
    id,
    className,
    href,
    style,
    dataset,
    hidden,
    parentElement: null,
    children: [],
    _textParts: [],
    getAttribute(name) {
      return Object.prototype.hasOwnProperty.call(attrMap, name) ? attrMap[name] : null;
    },
    get innerText() {
      if (explicitInnerText !== undefined) return explicitInnerText;
      const parts = [];
      for (const item of node._textParts) {
        if (typeof item === 'string') {
          parts.push(item);
        } else if (!item.hidden && item.style?.display !== 'none') {
          const text = item.innerText;
          if (!text) continue;
          if (BLOCK_TAGS.has(item.tagName)) {
            if (parts.length > 0 && !parts[parts.length - 1].endsWith('\n')) {
              parts.push('\n');
            }
            parts.push(text);
            parts.push('\n');
          } else {
            parts.push(text);
          }
        }
      }
      return parts.join('').replace(/\n{2,}/g, '\n').trim();
    },
    get textContent() {
      return node.innerText;
    },
    querySelectorAll(selector) {
      const targetTag = selector.toUpperCase();
      const matches = [];
      const walk = (curr) => {
        for (const child of curr.children) {
          if (child.tagName === targetTag) matches.push(child);
          walk(child);
        }
      };
      walk(node);
      return matches;
    },
  };

  for (const child of children) {
    if (typeof child === 'string') {
      node._textParts.push(child);
    } else if (child) {
      child.parentElement = node;
      node.children.push(child);
      node._textParts.push(child);
    }
  }
  return node;
}

function makeDoc(body, title = '闲鱼商品详情') {
  return {
    body,
    title,
    querySelectorAll(selector) {
      return body?.querySelectorAll ? body.querySelectorAll(selector) : [];
    },
  };
}

function runSerialized(url, doc) {
  const fn = new Function(
    'location',
    'document',
    `return (${extractVisiblePage.toString()})();`,
  );
  return fn({ href: url }, doc);
}

function runDirect(url, doc) {
  globalThis.location = { href: url };
  globalThis.document = doc;
  return extractVisiblePage();
}

test('extractVisiblePage is 100% self-contained when serialized for MV3 executeScript', () => {
  const body = el('body', {}, [
    el('main', { className: 'item-detail-main' }, [
      el('h1', {}, ['九成新索尼 A7M4 机身']),
      el('div', { className: 'price' }, ['¥12999.00']),
      el('div', { className: 'stats' }, [
        el('span', {}, ['1.2万+人浏览']),
        el('span', {}, ['88人想要']),
      ]),
    ]),
  ]);

  const result = runSerialized(
    'https://www.goofish.com/item?id=000987654',
    makeDoc(body, '九成新索尼 A7M4 机身_闲鱼'),
  );

  assert.equal(result.ok, true);
  assert.equal(result.page_type, 'detail');
  assert.equal(result.item.item_id, '987654');
  assert.equal(result.item.title, '九成新索尼 A7M4 机身');
  assert.equal(result.item.price, 12999);
  assert.equal(result.item.views, 12000);
  assert.equal(result.item.wants, 88);
  assert.equal(result.item.evidence.scope, 'main');
  assert.ok(result.item.evidence.views);
  assert.ok(result.item.evidence.wants);
  assert.ok(result.item.evidence.price);
});

test('detail page excludes recommendation and comment sections and ignores <del>/<s>/line-through/coupon/shipping prices', () => {
  const body = el('body', {}, [
    el('header', {}, [el('h1', { className: 'logo' }, ['闲鱼'])]),
    el('div', { className: 'item-main-info' }, [
      el('h1', { className: 'item-title' }, ['自用机械键盘 红轴 静音']),
      el('div', { className: 'price-box' }, [
        el('del', {}, ['¥599.00']),
        el('s', {}, ['¥499.00']),
        el('span', { style: { textDecoration: 'line-through' } }, ['¥459.00']),
        el('span', {}, ['原价 ¥429']),
        el('span', {}, ['运费 ¥12']),
        el('span', {}, ['领券减 ¥20']),
        el('span', { className: 'current-price' }, ['¥299.50']),
      ]),
      el('div', { className: 'metrics' }, ['320人浏览 · 15人想要']),
    ]),
    el('section', { className: 'recommend-section' }, [
      el('h2', {}, ['猜你喜欢']),
      el('div', {}, ['¥9.90 99999人浏览 8888人想要']),
    ]),
    el('div', { className: 'comment-list' }, [
      el('h3', {}, ['留言']),
      el('p', {}, ['¥100 5000人浏览 200人想要']),
    ]),
  ]);

  const result = runSerialized(
    'https://www.goofish.com/item?id=123456',
    makeDoc(body, '自用机械键盘 红轴 静音_闲鱼'),
  );

  assert.equal(result.ok, true);
  assert.equal(result.page_type, 'detail');
  assert.equal(result.item.title, '自用机械键盘 红轴 静音');
  assert.equal(result.item.price, 299.5);
  assert.equal(result.item.views, 320);
  assert.equal(result.item.wants, 15);
  assert.equal(result.item.evidence.scope, 'main');
  assert.equal(result.item.evidence.price, '¥299.50');
});

test('detail page skips site-logo h1 and falls back to document.title stripped of _闲鱼 / -闲鱼', () => {
  const body1 = el('body', {}, [
    el('h1', {}, ['闲鱼']),
    el('div', {}, ['¥88.00\n45人浏览\n3人想要']),
  ]);
  const r1 = runSerialized(
    'https://m.goofish.com/item?id=555',
    makeDoc(body1, 'Switch OLED 国行主机_闲鱼'),
  );
  assert.equal(r1.ok, true);
  assert.equal(r1.item.title, 'Switch OLED 国行主机');
  assert.equal(r1.item.evidence.scope, 'fallback');

  const body2 = el('body', {}, [
    el('div', {}, ['¥88.00\n45人浏览\n3人想要']),
  ]);
  const r2 = runSerialized(
    'https://2.taobao.com/item.htm?itemId=556',
    makeDoc(body2, 'AirPods Pro 2代 - 闲鱼'),
  );
  assert.equal(r2.ok, true);
  assert.equal(r2.item.item_id, '556');
  assert.equal(r2.item.title, 'AirPods Pro 2代');
});

test('detail page parses 100+, 1.2万+, 1.2w, 1.2W, 千, commas, exact 0, and missing null', () => {
  const cases = [
    { text: '100+人浏览\n1.2万+人想要', views: 100, wants: 12000 },
    { text: '1.2w次浏览\n2.5千人想要', views: 12000, wants: 2500 },
    { text: '浏览 1.2W+\n想要 1,234', views: 12000, wants: 1234 },
    { text: '浏览：0\n想要：0', views: 0, wants: 0 },
    { text: '全新未拆封 顺丰包邮', views: null, wants: null },
  ];

  for (const tc of cases) {
    const body = el('body', { innerText: tc.text });
    const result = runSerialized('https://goofish.com/item?id=42', makeDoc(body, '商品'));
    assert.equal(result.ok, true);
    assert.equal(result.item.views, tc.views, `views mismatch for: ${tc.text}`);
    assert.equal(result.item.wants, tc.wants, `wants mismatch for: ${tc.text}`);
    if (tc.views === null) {
      assert.equal(result.item.evidence.views, null);
    } else {
      assert.ok(result.item.evidence.views);
    }
    if (tc.wants === null) {
      assert.equal(result.item.evidence.wants, null);
    } else {
      assert.ok(result.item.evidence.wants);
    }
  }
});

test('detail page extracts sibling DOM node count+label and label+count pairs without cross-borrowing', () => {
  // Paired count-then-label siblings
  const body1 = el('body', {}, [
    el('main', { className: 'detail-main' }, [
      el('h1', {}, ['拍立得相机']),
      el('div', { className: 'stats' }, [
        el('div', { className: 'stat' }, [
          el('div', {}, ['128']),
          el('div', {}, ['人浏览']),
        ]),
        el('div', { className: 'stat' }, [
          el('div', {}, ['19']),
          el('div', {}, ['人想要']),
        ]),
      ]),
    ]),
  ]);
  const r1 = runSerialized('https://www.goofish.com/item?id=701', makeDoc(body1));
  assert.equal(r1.ok, true);
  assert.equal(r1.item.views, 128);
  assert.equal(r1.item.wants, 19);

  // Paired label-then-count siblings
  const body2 = el('body', {}, [
    el('main', { className: 'detail-main' }, [
      el('h1', {}, ['拍立得相机']),
      el('div', { className: 'stats' }, [
        el('div', {}, [el('div', {}, ['浏览']), el('div', {}, ['128'])]),
        el('div', {}, [el('div', {}, ['想要']), el('div', {}, ['0'])]),
      ]),
    ]),
  ]);
  const r2 = runSerialized('https://www.goofish.com/item?id=702', makeDoc(body2));
  assert.equal(r2.ok, true);
  assert.equal(r2.item.views, 128);
  assert.equal(r2.item.wants, 0);

  // Missing views count MUST NOT borrow neighboring wants count
  const body3 = el('body', {}, [
    el('main', { className: 'detail-main' }, [
      el('h1', {}, ['拍立得相机']),
      el('div', { className: 'stats' }, [
        el('div', {}, ['浏览']),
        el('div', {}, ['15']),
        el('div', {}, ['人想要']),
      ]),
    ]),
  ]);
  const r3 = runSerialized('https://www.goofish.com/item?id=703', makeDoc(body3));
  assert.equal(r3.ok, true);
  assert.equal(r3.item.views, null);
  assert.equal(r3.item.wants, 15);

  // Inline text missing views count must not borrow wants count either
  const body4 = el('body', { innerText: '浏览\n5人想要' });
  const r4 = runSerialized('https://www.goofish.com/item?id=704', makeDoc(body4));
  assert.equal(r4.ok, true);
  assert.equal(r4.item.views, null);
  assert.equal(r4.item.wants, 5);
});

test('detail page fallback excludes heading-marked recommendation sections without recommend class', () => {
  const body = el('body', {}, [
    el('div', {}, ['¥120.00\n25人浏览\n4人想要']),
    el('div', {}, [
      el('h2', {}, ['相似推荐']),
      el('div', {}, ['¥50.00\n9000人浏览\n600人想要']),
    ]),
    el('div', {}, [
      el('h2', {}, ['同店其他']),
      el('div', {}, ['¥60.00\n8000人浏览\n500人想要']),
    ]),
  ]);

  const result = runSerialized(
    'https://www.goofish.com/item?id=808',
    makeDoc(body, '二手显示器_闲鱼'),
  );
  assert.equal(result.ok, true);
  assert.equal(result.item.price, 120);
  assert.equal(result.item.views, 25);
  assert.equal(result.item.wants, 4);
});

test('detail page rejects all-zero item_id (000), non-numeric id, and conflicting id/itemId', () => {
  const doc = makeDoc(el('body', { innerText: '¥10\n10人浏览' }));

  const zero = runSerialized('https://www.goofish.com/item?id=000', doc);
  assert.equal(zero.ok, false);
  assert.equal(zero.code, 'invalid_item_id');

  const singleZero = runSerialized('https://www.goofish.com/item?itemId=0', doc);
  assert.equal(singleZero.ok, false);
  assert.equal(singleZero.code, 'invalid_item_id');

  const alpha = runSerialized('https://www.goofish.com/item?id=abc', doc);
  assert.equal(alpha.ok, false);
  assert.equal(alpha.code, 'invalid_item_id');

  const conflict = runSerialized('https://www.goofish.com/item?id=123&itemId=456', doc);
  assert.equal(conflict.ok, false);
  assert.equal(conflict.code, 'invalid_item_id');
});

test('my_listings page (/personal) extracts multiple cards, deduplicates by item_id, extracts status_hint, and excludes recommendations', () => {
  const body = el('body', {}, [
    el('div', { className: 'my-publish-list' }, [
      el('div', { className: 'item-card' }, [
        el('a', { href: '/item?id=001001' }, ['img']),
        el('a', { href: 'https://www.goofish.com/item?id=1001', className: 'card-title' }, ['iPad mini 6 64G']),
        el('div', { className: 'card-price' }, [
          el('del', {}, ['¥3299']),
          el('span', {}, ['¥2499']),
        ]),
        el('div', { className: 'card-stats' }, ['380人浏览 · 22人想要']),
        el('span', { className: 'status-tag' }, ['在售']),
      ]),
      el('div', { className: 'item-card', dataset: { itemId: '1002' } }, [
        el('div', { className: 'title' }, ['Kindle Paperwhite 5']),
        el('div', { className: 'price' }, ['¥680.50']),
        el('div', { className: 'stats' }, [
          el('div', {}, [el('div', {}, ['1.5w']), el('div', {}, ['人浏览'])]),
          el('div', {}, [el('div', {}, ['0']), el('div', {}, ['人想要'])]),
        ]),
        el('span', { className: 'badge' }, ['已下架']),
      ]),
      // Duplicate item 1001 should be deduplicated
      el('div', { className: 'item-card' }, [
        el('a', { href: '/item?itemId=1001' }, ['重复卡片 iPad mini 6']),
        el('div', {}, ['¥1999\n1人浏览']),
      ]),
      // Invalid id=000 card should be ignored
      el('div', { className: 'item-card' }, [
        el('a', { href: '/item?id=000' }, ['无效商品']),
        el('div', {}, ['¥1']),
      ]),
    ]),
    el('section', { className: 'guess-like' }, [
      el('h2', {}, ['猜你喜欢']),
      el('div', { className: 'item-card' }, [
        el('a', { href: '/item?id=9999' }, ['推荐商品不应被采集']),
        el('div', {}, ['¥99\n5000人浏览\n300人想要']),
      ]),
    ]),
  ]);

  const result = runSerialized(
    'https://www.goofish.com/personal?spm=a21ybx.home',
    makeDoc(body, '个人主页_闲鱼'),
  );

  assert.equal(result.ok, true);
  assert.equal(result.page_type, 'my_listings');
  assert.equal(result.items.length, 2);

  const first = result.items[0];
  assert.equal(first.item_id, '1001');
  assert.equal(first.title, 'iPad mini 6 64G');
  assert.equal(first.price, 2499);
  assert.equal(first.views, 380);
  assert.equal(first.wants, 22);
  assert.equal(first.status_hint, '在售');
  assert.ok(first.evidence.views);
  assert.ok(first.evidence.wants);
  assert.equal(first.evidence.price, '¥2499');

  const second = result.items[1];
  assert.equal(second.item_id, '1002');
  assert.equal(second.title, 'Kindle Paperwhite 5');
  assert.equal(second.price, 680.5);
  assert.equal(second.views, 15000);
  assert.equal(second.wants, 0);
  assert.equal(second.status_hint, '已下架');
});

test('my_listings page returns empty_list when zero valid cards are found', () => {
  const body = el('body', {}, [
    el('div', { className: 'empty' }, ['暂无发布商品']),
    el('section', { className: 'recommend' }, [
      el('h2', {}, ['为你推荐']),
      el('a', { href: '/item?id=8888' }, ['推荐商品']),
    ]),
  ]);

  const result = runSerialized(
    'https://www.goofish.com/personal',
    makeDoc(body, '个人主页_闲鱼'),
  );

  assert.equal(result.ok, false);
  assert.equal(result.code, 'empty_list');
  assert.equal(
    result.error,
    '当前列表页未识别到在售商品卡片，请切换到“我的发布/宝贝”标签后重试。',
  );
});

test('unsupported pages return structured unsupported_page error without throwing', () => {
  const doc = makeDoc(el('body', { innerText: '搜索结果' }));

  for (const url of [
    'https://www.goofish.com/search',
    'https://www.goofish.com/',
    'https://example.com/item?id=123',
    'https://2.taobao.com/personal',
  ]) {
    const result = runSerialized(url, doc);
    assert.equal(result.ok, false, `expected failure for ${url}`);
    assert.equal(result.code, 'unsupported_page', `expected unsupported_page for ${url}`);
    assert.equal(
      result.error,
      '请先打开闲鱼商品详情页，或“我的发布”商品列表页。',
    );
  }
});

test('legacy extractVisibleListing remains compatible for detail pages and throws on errors', () => {
  const body = el('body', { innerText: '¥19.90\n浏览 1.2万\n想要 3' });
  globalThis.location = { href: 'https://www.goofish.com/item?id=123456' };
  globalThis.document = makeDoc(body, '旧调用商品_闲鱼');

  const item = extractVisibleListing();
  assert.equal(item.item_id, '123456');
  assert.equal(item.title, '旧调用商品');
  assert.equal(item.price, 19.9);
  assert.equal(item.views, 12000);
  assert.equal(item.wants, 3);

  globalThis.location = { href: 'https://www.goofish.com/search' };
  assert.throws(() => extractVisibleListing(), /商品详情页/);

  globalThis.location = { href: 'https://www.goofish.com/item?id=000' };
  assert.throws(() => extractVisibleListing(), /商品编号/);
});

test('public search and seller pages read visible listings without mixing recommendations or own listings', () => {
  const cards = makeDoc(el('body', {}, [
    el('main', {}, [
      el('div', { className: 'feeds-list' }, [
        el('article', { className: 'feeds-card', dataset: { sellerId: 'shop_1' } }, [
          el('a', { href: '/item?id=501' }, [el('h2', {}, ['Seedance 文生视频额度'])]),
          el('span', {}, ['¥18.00']),
          el('span', {}, ['0 人想要']),
        ]),
        el('a', { className: 'feeds-card', href: '/item?id=502' }, [
          el('span', { className: 'title' }, ['Seedance 图生视频服务']),
          el('span', {}, ['¥29']),
        ]),
      ]),
      el('section', { className: 'recommend-list' }, [
        el('a', { href: '/item?id=999' }, ['无关推荐商品']),
      ]),
    ]),
  ]));
  const search = runSerialized('https://www.goofish.com/search?q=Seedance', cards);
  assert.equal(search.page_type, 'search_results');
  assert.deepEqual(search.items.map(({ item_id, title, wants, seller_id }) => [item_id, title, wants, seller_id]), [
    ['501', 'Seedance 文生视频额度', 0, 'shop_1'],
    ['502', 'Seedance 图生视频服务', null, null],
  ]);
  const seller = runSerialized('https://www.goofish.com/personal?userId=shop_1', cards);
  assert.equal(seller.page_type, 'seller_listings');
  assert.deepEqual(seller.items.map(({ seller_id }) => seller_id), ['shop_1', 'shop_1']);
  assert.equal(runSerialized('https://www.goofish.com/personal', cards).page_type, 'my_listings');
  assert.equal(runSerialized('https://www.goofish.com/search?q=Seedance',
    makeDoc(el('body', {}, ['非法访问']))).code, 'access_gate');
});

test('public card reads a visible price element and does not use a price inside the title', () => {
  const body = el('body', {}, [el('main', {}, [
    el('article', { className: 'feeds-card' }, [
      el('a', { href: '/item?id=501' }, [el('h2', {}, ['Seedance ¥1体验'])]),
      el('span', { className: 'price--ab12' }, ['8.90']),
      el('span', { className: 'seller-info', dataset: { userId: 'public_shop' } }, ['公开卖家']),
    ]),
    el('article', { className: 'feeds-card' }, [
      el('a', { href: '/item?id=502' }, [el('h2', {}, ['Seedance ¥1教程'])]),
      el('span', { className: 'shipping-price' }, ['¥20.00']),
    ]),
  ])]);
  const { items } = runSerialized('https://www.goofish.com/search?q=Seedance', makeDoc(body));
  assert.deepEqual(items.map(({ price, seller_id }) => [price, seller_id]), [[8.9, 'public_shop'], [null, null]]);
});

test('detail queue revisits popular items and rotates the remaining attempts across cards', () => {
  const cards = ['101', '102', '103', '104'].map((item_id) => ({ item_id, wants: null }));
  const known = [{ item_id: '101', want_count: 100 }, { item_id: '102', want_count: 3 }];
  const selected = detailQueue(cards, known, 2, { 102: 11, 103: 10 });
  assert.deepEqual(selected.map((item) => item.item_id), ['101', '104']);
});

test('direct invocation also works identically to serialized invocation', () => {
  const body = el('body', {}, [
    el('div', { className: 'publish-list' }, [
      el('a', { className: 'card', href: '/item?id=3001' }, [
        el('div', { className: 'title' }, ['全新耳机']),
        el('div', {}, ['¥199']),
        el('div', {}, ['50人浏览 2人想要 已卖出']),
      ]),
    ]),
  ]);

  const result = runDirect('https://www.goofish.com/my-publish', makeDoc(body));
  assert.equal(result.ok, true);
  assert.equal(result.page_type, 'my_listings');
  assert.equal(result.items.length, 1);
  assert.equal(result.items[0].item_id, '3001');
  assert.equal(result.items[0].status_hint, '已卖出');
});

test('handles split-node prices, single-line multi-metric label-first text, and avoids title-wrap/status false positives', () => {
  const detailBody = el('body', {}, [
    el('main', { className: 'item-detail' }, [
      el('div', { className: 'title-wrap' }, [
        el('span', { className: 'item-title' }, ['已下架绝版复古胶片机']),
        el('div', { className: 'price-row' }, [
          el('del', {}, [el('span', {}, ['¥']), el('span', {}, ['599'])]),
          el('span', {}, ['¥']),
          el('span', {}, ['299']),
          el('span', {}, ['.']),
          el('span', {}, ['50']),
        ]),
      ]),
      el('div', { className: 'stats' }, ['浏览 128 想要 15']),
    ]),
  ]);

  const detail = runSerialized('https://www.goofish.com/item?id=9001', makeDoc(detailBody));
  assert.equal(detail.ok, true);
  assert.equal(detail.item.title, '已下架绝版复古胶片机');
  assert.equal(detail.item.price, 299.5);
  assert.equal(detail.item.evidence.price, '¥299.50');
  assert.equal(detail.item.views, 128);
  assert.equal(detail.item.wants, 15);

  const listBody = el('body', {}, [
    el('div', { className: 'publish-list' }, [
      el('div', { className: 'item-card' }, [
        el('a', { href: '/item?id=4001', className: 'title' }, ['已下架绝版复古胶片机']),
        el('div', {}, ['¥299.50']),
        el('span', { className: 'status-badge' }, ['在售']),
      ]),
      el('div', { className: 'item-card' }, [
        el('a', { href: '/item?id=4002', className: 'title' }, ['绝版在售款手办']),
        el('div', {}, ['¥88']),
      ]),
      el('div', { className: 'item-card' }, [
        el('a', { href: '/item?id=4003', className: 'title' }, ['新品键盘']),
        el('div', {}, ['¥188']),
        el('span', { className: 'tag' }, ['审核中']),
      ]),
    ]),
  ]);

  const listRes = runSerialized('https://m.goofish.com/seller/items', makeDoc(listBody));
  assert.equal(listRes.ok, true);
  assert.equal(listRes.items.length, 3);
  assert.equal(listRes.items[0].status_hint, '在售');
  assert.equal(listRes.items[1].status_hint, null);
  assert.equal(listRes.items[2].status_hint, '审核中');
});

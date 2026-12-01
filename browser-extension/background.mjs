import { extractVisiblePage } from './extract.mjs';
import { advanceMarketList } from './list-navigation.mjs';
import {
  detailQueue, listingUrl, marketPageUrl, MARKET_ORIGINS, MARKET_SETTINGS, MARKET_STATUS,
  MAX_MARKET_ITEMS, mergeDetail, parseMarketPage, sampleItems,
} from './market.mjs';
import { createWorkbenchClient, DEFAULT_API_BASE } from './workbench.mjs';

const ALARM = 'fishcompass-market';
const PERIOD_MINUTES = 360;
const DETAIL_ATTEMPTS = 'marketDetailAttempts';
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const recentPages = new Map();
let scan = null;

async function settings() {
  const stored = await chrome.storage.local.get([MARKET_SETTINGS, 'apiBase']);
  return { ...stored[MARKET_SETTINGS], apiBase: stored.apiBase || DEFAULT_API_BASE };
}

async function reconcileAlarm() {
  const config = await settings();
  const active = config.enabled && (config.keywords?.length || config.sellers?.length)
    && await chrome.permissions.contains({ origins: MARKET_ORIGINS });
  if (active && !await chrome.alarms.get(ALARM)) {
    await chrome.alarms.create(ALARM, { delayInMinutes: PERIOD_MINUTES, periodInMinutes: PERIOD_MINUTES });
  } else if (!active) {
    await chrome.alarms.clear(ALARM);
  }
}

function errorText(error) {
  return error instanceof Error ? error.message : String(error);
}

async function status(data) {
  await chrome.storage.local.set({ [MARKET_STATUS]: { ...data, updatedAt: new Date().toISOString() } });
}

async function readTab(tabId, expected, timeout = 14_000) {
  let lastError = '页面加载超时，请检查闲鱼页面或登录状态。';
  const deadline = Date.now() + timeout;
  do {
    const tab = await chrome.tabs.get(tabId);
    if (tab.status === 'complete') {
      const actual = new URL(tab.url || 'about:blank');
      if (/^login\.|^passport\.|\/login(?:\/|$)|\/captcha(?:\/|$)/i.test(actual.hostname + actual.pathname)) {
        throw new Error('闲鱼要求登录或验证，请在浏览器中处理后再采集。');
      }
      if (expected(actual)) {
        const [entry] = await chrome.scripting.executeScript({ target: { tabId }, func: extractVisiblePage });
        const result = entry?.result;
        if (result?.code === 'access_gate') throw new Error(result.error);
        if (result?.ok && expected(new URL(result.url)) && (
          result.page_type !== 'detail' ||
          (result.item?.evidence?.scope === 'main' && result.item.title && !/^闲鱼(?:网页版)?$/.test(result.item.title)
            && (result.item.price !== null || result.item.wants !== null || result.item.views !== null))
        )) return result;
        lastError = result?.error || '页面未显示可核对的商品字段。';
      }
    }
    await sleep(650);
  } while (Date.now() < deadline);
  throw new Error(lastError);
}

function matchesMarket(expected) {
  const target = parseMarketPage(expected);
  return (current) => {
    const actual = parseMarketPage(current);
    if (actual?.kind !== target.kind) return false;
    return target.kind === 'search' ? actual.key.toLowerCase() === target.key.toLowerCase() : actual.key === target.key;
  };
}

async function savePage(client, page, items, cap = 50) {
  const rows = sampleItems(items).slice(0, cap);
  if (!rows.length) throw new Error('这一页没有在售且标题可识别的商品。');
  return client.saveMarketSample({ page_url: page.url, observed_at: new Date().toISOString(), items: rows });
}

function isGate(error) {
  return /登录或验证|安全验证|访问受限/.test(errorText(error));
}

async function expandList(tabId, firstPage, matches, cap, deep) {
  const cards = new Map(firstPage.items.map((item) => [item.item_id, item]));
  let page = firstPage;
  let quiet = 0;
  let nextPages = 0;
  const maxNextPages = deep ? 4 : 2;
  for (let step = 0; step < (deep ? 24 : 12) && cards.size < cap; step += 1) {
    const tab = await chrome.tabs.get(tabId);
    if (!tab.url || !matches(new URL(tab.url))) break;
    const lastItemId = page.items.at(-1).item_id;
    let advanced;
    try {
      [advanced] = await chrome.scripting.executeScript({
        target: { tabId }, func: advanceMarketList, args: [lastItemId, nextPages < maxNextPages],
      });
    } catch (error) {
      return { items: [...cards.values()].slice(0, cap), stop: error };
    }
    if (advanced?.result === 'next') nextPages += 1;
    await sleep(advanced?.result === 'scroll' ? 300 : 850);
    try {
      page = await readTab(tabId, matches, 2_600);
    } catch (error) {
      return { items: [...cards.values()].slice(0, cap), stop: error };
    }
    const oldSize = cards.size;
    for (const item of page.items) if (!cards.has(item.item_id)) cards.set(item.item_id, item);
    const idle = cards.size === oldSize && advanced?.result !== 'scroll';
    quiet = idle ? quiet + 1 : 0;
    if (quiet >= 2) break;
  }
  return { items: [...cards.values()].slice(0, cap), stop: null };
}

async function runScan(activePage = null) {
  const config = await settings();
  if (!await chrome.permissions.contains({ origins: MARKET_ORIGINS })) {
    throw new Error('请先授权插件读取闲鱼站点。');
  }
  const targets = activePage ? [activePage.url] : [
    ...(config.keywords || []).map((key) => marketPageUrl({ kind: 'search', key })),
    ...(config.sellers || []).map((key) => marketPageUrl({ kind: 'seller', key })),
  ];
  if (!targets.length) throw new Error('请先添加关键词或关注一个同行主页。');

  const client = createWorkbenchClient(config.apiBase);
  let workerTabId;
  let scanned = 0;
  let count = 0;
  let detailsRead = 0;
  let detailsTried = 0;
  const coverage = { wants: 0, views: 0, price_fen: 0, seller_id: 0 };
  const failures = [];
  try {
    await status({ state: 'running', message: `正在采集 ${targets.length} 个来源…` });
    const probe = await client.marketOpportunities({ limit: 1 });
    const cap = probe.coverage ? MAX_MARKET_ITEMS : 50;
    const { [DETAIL_ATTEMPTS]: attempts = {} } = await chrome.storage.local.get(DETAIL_ATTEMPTS);
    const tab = await chrome.tabs.create({
      url: activePage ? 'about:blank' : targets[0],
      active: false,
    });
    workerTabId = tab.id;
    for (const [index, target] of targets.entries()) {
      try {
        if (!activePage && index > 0) await chrome.tabs.update(workerTabId, { url: target });
        const listTabId = activePage?.tabId ?? workerTabId;
        const matches = matchesMarket(target);
        const page = await readTab(listTabId, matches);
        const expanded = await expandList(listTabId, page, matches, cap, Boolean(activePage));
        const validIds = new Set(sampleItems(expanded.items).map((item) => item.item_id));
        const cards = expanded.items.filter((item) => validIds.has(item.item_id));
        const source = parseMarketPage(target);
        const key = source.kind === 'search' ? source.key.toLowerCase() : source.key;
        const previous = await client.marketOpportunities({ source: `browser-${source.kind}:${key}`, limit: 100 });
        const choices = detailQueue(cards, previous.items, activePage ? 24 : 8, attempts);
        const details = new Map();
        let gateError = expanded.stop && isGate(expanded.stop) ? expanded.stop : null;
        const deadline = Date.now() + (activePage ? 80_000 : 35_000);
        const initial = await savePage(client, page, cards, cap);
        count += initial.item_count;
        scanned += 1;
        await status({ state: 'running', message: `「${source.key}」已入库 ${initial.item_count} 条，正在补采详情…` });
        for (const card of choices) {
          if (gateError || Date.now() >= deadline) break;
          attempts[card.item_id] = Date.now();
          detailsTried += 1;
          try {
            await sleep(900);
            await chrome.tabs.update(workerTabId, { url: listingUrl(card.item_id) });
            const isDetail = (url) =>
              MARKET_ORIGINS.includes(`${url.origin}/*`) && url.pathname.replace(/\/+$/, '') === '/item'
                && (url.searchParams.get('id') || url.searchParams.get('itemId')) === card.item_id;
            const detail = await readTab(workerTabId, isDetail, 4_800);
            details.set(card.item_id, detail.item);
            detailsRead += 1;
          } catch (error) {
            if (isGate(error)) {
              gateError = error;
              break;
            }
          }
        }
        const recentAttempts = Object.entries(attempts).filter(([, stamp]) => Date.now() - stamp < 7 * 86_400_000)
          .sort((a, b) => b[1] - a[1]).slice(0, 2000);
        await chrome.storage.local.set({ [DETAIL_ATTEMPTS]: Object.fromEntries(recentAttempts) });
        const items = cards.map((card) => mergeDetail(card, details.get(card.item_id)));
        if (details.size) await savePage(client, page, items, cap);
        for (const row of sampleItems(items)) {
          coverage.wants += Number(row.want_count !== null);
          coverage.views += Number(row.view_count !== null);
          coverage.price_fen += Number(row.price_fen !== null);
          coverage.seller_id += Number(row.seller_id !== null);
        }
        if (gateError || expanded.stop) throw gateError || expanded.stop;
      } catch (error) {
        const source = parseMarketPage(target);
        failures.push(`${source?.key || '当前页'}：${errorText(error)}`);
        if (isGate(error) || error.isNetworkError) break;
      }
      await status({ state: 'running', message: `已处理 ${index + 1}/${targets.length} 个来源，已入库 ${count} 条商品观测。` });
    }
    const message = `成功 ${scanned}/${targets.length} 个来源，入库 ${count} 条，详情读取 ${detailsRead}/${detailsTried}。本轮识别到标价 ${coverage.price_fen}、想要 ${coverage.wants}、浏览 ${coverage.views}、卖家 ${coverage.seller_id} 条。`;
    await status({ state: failures.length ? 'warning' : 'done', message, failures });
  } catch (error) {
    await status({ state: 'error', message: errorText(error) });
  } finally {
    if (workerTabId != null) await chrome.tabs.remove(workerTabId).catch(() => {});
  }
}

function beginScan(activePage) {
  if (scan) return false;
  scan = runScan(activePage).catch((error) => status({ state: 'error', message: errorText(error) }))
    .finally(() => { scan = null; });
  return true;
}

async function autoRead(tab) {
  const page = parseMarketPage(tab?.url);
  if (!page || !tab.active || tab.status !== 'complete' || scan) return;
  const config = await settings();
  if (!config.enabled || !await chrome.permissions.contains({ origins: MARKET_ORIGINS })) return;

  const key = marketPageUrl(page);
  const now = Date.now();
  for (const [url, previous] of recentPages) {
    if (now - previous > 300_000) recentPages.delete(url);
  }
  if (scan || recentPages.has(key)) return;
  recentPages.set(key, now);
  try {
    const snapshot = await readTab(tab.id, matchesMarket(tab.url));
    const client = createWorkbenchClient(config.apiBase);
    const probe = await client.marketOpportunities({ limit: 1 });
    await savePage(client, snapshot, snapshot.items, probe.coverage ? MAX_MARKET_ITEMS : 50);
    await chrome.storage.local.set({ marketLastAutoPage: new Date().toISOString() });
  } catch {
    recentPages.delete(key);
  }
}

chrome.runtime.onInstalled.addListener(() => { void reconcileAlarm(); });
chrome.runtime.onStartup.addListener(() => { void reconcileAlarm(); });
chrome.permissions.onRemoved.addListener(() => { void reconcileAlarm(); });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name !== ALARM) return;
  void settings().then((config) => {
    if (config.enabled) beginScan();
  });
});
chrome.tabs.onUpdated.addListener((_id, change, tab) => {
  if (change.status === 'complete' || change.url) void autoRead(tab).catch(() => {});
});
chrome.tabs.onActivated.addListener(({ tabId }) => {
  void chrome.tabs.get(tabId).then(autoRead).catch(() => {});
});
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (sender.url !== chrome.runtime.getURL('popup.html')) return false;
  if (message?.type === 'market-settings-changed') {
    void reconcileAlarm().then(() => sendResponse({ ok: true })).catch((error) =>
      sendResponse({ ok: false, error: errorText(error) }));
    return true;
  }
  if (message?.type === 'market-scan') {
    const activePage = message.activePage;
    if (activePage && (!Number.isInteger(activePage.tabId) || !parseMarketPage(activePage.url))) {
      sendResponse({ ok: false, error: '当前页不是支持的闲鱼搜索或同行主页。' });
      return false;
    }
    const started = beginScan(activePage);
    sendResponse({ ok: started, error: started ? null : '正在采集，请等待本轮完成。' });
  }
  return false;
});

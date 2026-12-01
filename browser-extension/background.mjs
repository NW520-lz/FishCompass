import { extractVisiblePage } from './extract.mjs';
import {
  listingUrl, marketPageUrl, MARKET_ORIGINS, MARKET_SETTINGS, MARKET_STATUS,
  mergeDetail, parseMarketPage, sampleItems,
} from './market.mjs';
import { createWorkbenchClient, DEFAULT_API_BASE } from './workbench.mjs';

const ALARM = 'fishcompass-market';
const PERIOD_MINUTES = 360;
const DETAIL_LIMIT = 4;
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

async function readTab(tabId, expected) {
  let lastError = '页面加载超时，请检查闲鱼页面或登录状态。';
  const deadline = Date.now() + 14_000;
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

async function savePage(client, page, items) {
  const rows = sampleItems(items);
  if (!rows.length) throw new Error('这一页没有在售且标题可识别的商品。');
  return client.saveMarketSample({ page_url: page.url, observed_at: new Date().toISOString(), items: rows });
}

function isGate(error) {
  return /登录或验证|安全验证|访问受限/.test(errorText(error));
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
  let detailCount = 0;
  const failures = [];
  try {
    await status({ state: 'running', message: `正在采集 ${targets.length} 个来源…` });
    await client.marketOpportunities({ limit: 1 });
    const tab = await chrome.tabs.create({
      url: activePage ? 'about:blank' : targets[0],
      active: false,
    });
    workerTabId = tab.id;
    for (const [index, target] of targets.entries()) {
      try {
        if (!activePage && index > 0) await chrome.tabs.update(workerTabId, { url: target });
        const page = await readTab(activePage?.tabId ?? workerTabId, matchesMarket(target));
        const choices = page.items.filter((item) => sampleItems([item]).length)
          .sort((a, b) => (b.wants ?? -1) - (a.wants ?? -1)).slice(0, DETAIL_LIMIT);
        const details = new Map();
        let gateError;
        for (const card of choices) {
          try {
            await sleep(900);
            await chrome.tabs.update(workerTabId, { url: listingUrl(card.item_id) });
            const detail = await readTab(workerTabId, (url) =>
              MARKET_ORIGINS.includes(`${url.origin}/*`) && url.pathname.replace(/\/+$/, '') === '/item'
                && (url.searchParams.get('id') || url.searchParams.get('itemId')) === card.item_id
            );
            details.set(card.item_id, detail.item);
          } catch (error) {
            if (isGate(error)) {
              gateError = error;
              break;
            }
          }
        }
        const saved = await savePage(client, page, page.items.map((card) => mergeDetail(card, details.get(card.item_id))));
        count += saved.item_count;
        detailCount += [...details.values()].filter((item) => item.wants !== null || item.views !== null).length;
        scanned += 1;
        if (gateError) throw gateError;
      } catch (error) {
        const source = parseMarketPage(target);
        failures.push(`${source?.key || '当前页'}：${errorText(error)}`);
        if (isGate(error) || error.isNetworkError) break;
      }
      await status({ state: 'running', message: `已处理 ${index + 1}/${targets.length} 个来源，已入库 ${count} 条商品观测。` });
    }
    const message = `成功 ${scanned}/${targets.length} 个来源，入库 ${count} 条商品观测，${detailCount} 个抽样详情显示热度。`;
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
    await savePage(createWorkbenchClient(config.apiBase), snapshot, snapshot.items);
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

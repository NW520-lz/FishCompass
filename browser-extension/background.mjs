import { extractVisiblePage } from './extract.mjs';
import { advanceMarketList } from './list-navigation.mjs';
import {
  buildExploreTargets, detailQueue, EXPLORE_SETTINGS, EXPLORE_STATUS, listingUrl,
  marketPageUrl, MARKET_ORIGINS, MARKET_SETTINGS, MARKET_STATUS, MAX_MARKET_ITEMS,
  mergeDetail, normalizeExploreSettings, parseMarketPage, sampleItems,
} from './market.mjs';
import { createWorkbenchClient, DEFAULT_API_BASE } from './workbench.mjs';

const ALARM = 'fishcompass-market';
const EXPLORE_ALARM = 'fishcompass-explore';
const PERIOD_MINUTES = 360;
const EXPLORE_KEYWORD_DELAY_MS = 1_200;
const DETAIL_ATTEMPTS = 'marketDetailAttempts';
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const recentPages = new Map();
let activeJob = null;
let stopExploreRequested = false;

class ExploreStoppedError extends Error {
  constructor() {
    super('已手动停止商机探索。');
    this.name = 'ExploreStoppedError';
  }
}

async function sleepInterruptible(ms, shouldStop) {
  const deadline = Date.now() + ms;
  while (Date.now() < deadline) {
    if (shouldStop()) return;
    await sleep(Math.min(150, deadline - Date.now()));
  }
}

async function settings() {
  const stored = await chrome.storage.local.get([MARKET_SETTINGS, 'apiBase']);
  return { ...stored[MARKET_SETTINGS], apiBase: stored.apiBase || DEFAULT_API_BASE };
}

async function exploreSettings() {
  const stored = await chrome.storage.local.get([EXPLORE_SETTINGS, 'apiBase']);
  return {
    ...normalizeExploreSettings(stored[EXPLORE_SETTINGS]),
    apiBase: stored.apiBase || DEFAULT_API_BASE,
  };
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

async function reconcileExploreAlarm() {
  const config = await exploreSettings();
  const active = config.enabled && await chrome.permissions.contains({ origins: MARKET_ORIGINS });
  if (active && !await chrome.alarms.get(EXPLORE_ALARM)) {
    await chrome.alarms.create(EXPLORE_ALARM, { delayInMinutes: PERIOD_MINUTES, periodInMinutes: PERIOD_MINUTES });
  } else if (!active) {
    await chrome.alarms.clear(EXPLORE_ALARM);
  }
}

async function reconcileAllAlarms() {
  await Promise.all([reconcileAlarm(), reconcileExploreAlarm()]);
}

function errorText(error) {
  return error instanceof Error ? error.message : String(error);
}

async function status(data) {
  await chrome.storage.local.set({ [MARKET_STATUS]: { ...data, updatedAt: new Date().toISOString() } });
}

async function exploreStatus(data) {
  await chrome.storage.local.set({ [EXPLORE_STATUS]: { ...data, updatedAt: new Date().toISOString() } });
}

async function readTab(tabId, expected, timeout = 14_000, shouldStop = () => false) {
  let lastError = '页面加载超时，请检查闲鱼页面或登录状态。';
  const deadline = Date.now() + timeout;
  do {
    if (shouldStop()) throw new ExploreStoppedError();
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
    await sleepInterruptible(650, shouldStop);
  } while (Date.now() < deadline);
  if (shouldStop()) throw new ExploreStoppedError();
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

async function expandList(tabId, firstPage, matches, cap, deep, shouldStop = () => false) {
  const cards = new Map(firstPage.items.map((item) => [item.item_id, item]));
  let page = firstPage;
  let quiet = 0;
  let nextPages = 0;
  const maxNextPages = deep ? 4 : 2;
  for (let step = 0; step < (deep ? 24 : 12) && cards.size < cap; step += 1) {
    if (shouldStop()) return { items: [...cards.values()].slice(0, cap), stop: new ExploreStoppedError() };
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
    await sleepInterruptible(advanced?.result === 'scroll' ? 300 : 850, shouldStop);
    if (shouldStop()) return { items: [...cards.values()].slice(0, cap), stop: new ExploreStoppedError() };
    try {
      page = await readTab(tabId, matches, 2_600, shouldStop);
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

async function runExplore(options = {}) {
  const storedConfig = await exploreSettings();
  const config = normalizeExploreSettings({
    ...storedConfig,
    mode: options.mode ?? storedConfig.mode,
    maxKeywords: options.maxKeywords ?? storedConfig.maxKeywords,
  });

  let workerTabId = null;
  let currentKeyword = null;
  let progressIndex = 0;
  let totalKeywords = 0;
  let itemsSaved = 0;
  let detailsRead = 0;
  let keywordsScanned = 0;
  let hitGate = false;
  const failures = [];
  const shouldStop = () => stopExploreRequested;

  const writeProgress = (state, message) => exploreStatus({
    state,
    mode: config.mode,
    currentKeyword,
    progressIndex,
    totalKeywords,
    itemsSaved,
    detailsRead,
    keywordsScanned,
    message,
    failures: [...failures],
  });

  try {
    if (!await chrome.permissions.contains({ origins: MARKET_ORIGINS })) {
      throw new Error('请先授权插件读取闲鱼站点。');
    }

    await writeProgress('running', '正在向本机 FishCompass 获取商机探索关键词计划…');
    const client = createWorkbenchClient(storedConfig.apiBase);
    const plan = await client.explorePlan({
      mode: config.mode,
      max_keywords: config.maxKeywords,
      exclude_recent_hours: 6,
    });
    if (shouldStop()) {
      await writeProgress('stopped', '已手动停止商机探索。');
      return;
    }

    const targets = buildExploreTargets(plan?.keywords ?? []);
    totalKeywords = targets.length;
    if (!targets.length) {
      await writeProgress('done', '当前暂无待探索的新关键词，请稍后再试。');
      return;
    }

    const probe = await client.marketOpportunities({ limit: 1 });
    const cap = probe.coverage ? MAX_MARKET_ITEMS : 50;
    const { [DETAIL_ATTEMPTS]: attempts = {} } = await chrome.storage.local.get(DETAIL_ATTEMPTS);

    if (shouldStop()) {
      await writeProgress('stopped', '已手动停止商机探索。');
      return;
    }

    const tab = await chrome.tabs.create({ url: targets[0].url, active: false });
    workerTabId = tab.id;

    for (const [index, target] of targets.entries()) {
      if (shouldStop()) break;
      currentKeyword = target.keyword;
      progressIndex = index + 1;
      try {
        if (index > 0) {
          await sleepInterruptible(EXPLORE_KEYWORD_DELAY_MS, shouldStop);
          if (shouldStop()) break;
          await chrome.tabs.update(workerTabId, { url: target.url });
        }
        await writeProgress('running', `正在探索「${target.keyword}」（${progressIndex}/${totalKeywords}）…`);
        const matches = matchesMarket(target.url);
        const page = await readTab(workerTabId, matches, 14_000, shouldStop);
        if (shouldStop()) break;

        const expanded = await expandList(workerTabId, page, matches, cap, false, shouldStop);
        if (shouldStop()) break;

        let gateError = expanded.stop && isGate(expanded.stop) ? expanded.stop : null;
        if (gateError) throw gateError;

        const validIds = new Set(sampleItems(expanded.items).map((item) => item.item_id));
        const cards = expanded.items.filter((item) => validIds.has(item.item_id));
        const previous = await client.marketOpportunities({
          source: `browser-search:${target.keyword.toLowerCase()}`,
          limit: 100,
        });
        const initial = await savePage(client, page, cards, cap);
        itemsSaved += initial.item_count;
        keywordsScanned += 1;
        await writeProgress('running', `「${target.keyword}」已入库 ${initial.item_count} 条，正在补采详情…`);

        const choices = detailQueue(cards, previous.items, 6, attempts);
        const details = new Map();
        const deadline = Date.now() + 25_000;
        for (const card of choices) {
          if (shouldStop() || gateError || Date.now() >= deadline) break;
          attempts[card.item_id] = Date.now();
          try {
            await sleepInterruptible(900, shouldStop);
            if (shouldStop()) break;
            await chrome.tabs.update(workerTabId, { url: listingUrl(card.item_id) });
            const isDetail = (url) =>
              MARKET_ORIGINS.includes(`${url.origin}/*`) && url.pathname.replace(/\/+$/, '') === '/item'
                && (url.searchParams.get('id') || url.searchParams.get('itemId')) === card.item_id;
            const detail = await readTab(workerTabId, isDetail, 4_800, shouldStop);
            details.set(card.item_id, detail.item);
            detailsRead += 1;
          } catch (error) {
            if (error instanceof ExploreStoppedError) break;
            if (isGate(error)) {
              gateError = error;
              break;
            }
          }
        }

        const recentAttempts = Object.entries(attempts).filter(([, stamp]) => Date.now() - stamp < 7 * 86_400_000)
          .sort((a, b) => b[1] - a[1]).slice(0, 2000);
        await chrome.storage.local.set({ [DETAIL_ATTEMPTS]: Object.fromEntries(recentAttempts) });

        if (details.size) {
          const items = cards.map((card) => mergeDetail(card, details.get(card.item_id)));
          await savePage(client, page, items, cap);
        }

        if (gateError) throw gateError;
        if (expanded.stop && !(expanded.stop instanceof ExploreStoppedError)) throw expanded.stop;
      } catch (error) {
        if (error instanceof ExploreStoppedError) break;
        failures.push(`${target.keyword}：${errorText(error)}`);
        if (isGate(error)) {
          hitGate = true;
          break;
        }
        if (error.isNetworkError) break;
      }

      if (!shouldStop()) {
        await writeProgress(
          'running',
          `已探索 ${progressIndex}/${totalKeywords} 个关键词，累计入库 ${itemsSaved} 条，补采详情 ${detailsRead} 条。`
        );
      }
    }

    currentKeyword = null;
    if (shouldStop()) {
      await writeProgress(
        'stopped',
        `已手动停止商机探索：完成 ${keywordsScanned}/${totalKeywords} 个词，入库 ${itemsSaved} 条，补采详情 ${detailsRead} 条。`
      );
    } else if (hitGate) {
      await writeProgress(
        'warning',
        `闲鱼触发登录或安全验证，已立即停止探索。请在浏览器处理验证后再试（已完成 ${keywordsScanned}/${totalKeywords} 个词，入库 ${itemsSaved} 条）。`
      );
    } else {
      const message = `商机探索完成：成功 ${keywordsScanned}/${totalKeywords} 个词，入库 ${itemsSaved} 条，补采详情 ${detailsRead} 条。`;
      await writeProgress(failures.length ? 'warning' : 'done', message);
    }
  } catch (error) {
    currentKeyword = null;
    if (error instanceof ExploreStoppedError) {
      await writeProgress(
        'stopped',
        `已手动停止商机探索：完成 ${keywordsScanned}/${totalKeywords} 个词，入库 ${itemsSaved} 条，补采详情 ${detailsRead} 条。`
      );
    } else {
      await writeProgress('error', errorText(error));
    }
  } finally {
    stopExploreRequested = false;
    if (workerTabId != null) await chrome.tabs.remove(workerTabId).catch(() => {});
  }
}

function beginScan(activePage) {
  if (activeJob) {
    return {
      ok: false,
      error: activeJob.kind === 'explore'
        ? '正在执行商机自动探索，请等待完成或先停止探索。'
        : '正在采集，请等待本轮完成。',
    };
  }
  const promise = runScan(activePage)
    .catch((error) => status({ state: 'error', message: errorText(error) }))
    .finally(() => { activeJob = null; });
  activeJob = { kind: 'scan', promise };
  return { ok: true, error: null };
}

function beginExplore(options = {}) {
  if (activeJob) {
    return {
      ok: false,
      error: activeJob.kind === 'scan'
        ? '正在执行市场采集，请等待本轮完成后再开始商机探索。'
        : '商机探索正在运行中，请等待完成或点击停止探索。',
    };
  }
  stopExploreRequested = false;
  const promise = runExplore(options)
    .catch((error) => exploreStatus({ state: 'error', message: errorText(error) }))
    .finally(() => {
      activeJob = null;
      stopExploreRequested = false;
    });
  activeJob = { kind: 'explore', promise };
  return { ok: true, error: null };
}

function requestStopExplore() {
  if (activeJob?.kind !== 'explore') {
    return { ok: true, stopped: false };
  }
  stopExploreRequested = true;
  return { ok: true, stopped: true };
}

async function autoRead(tab) {
  const page = parseMarketPage(tab?.url);
  if (!page || !tab.active || tab.status !== 'complete' || activeJob) return;
  const config = await settings();
  if (!config.enabled || !await chrome.permissions.contains({ origins: MARKET_ORIGINS })) return;

  const key = marketPageUrl(page);
  const now = Date.now();
  for (const [url, previous] of recentPages) {
    if (now - previous > 300_000) recentPages.delete(url);
  }
  if (activeJob || recentPages.has(key)) return;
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

chrome.runtime.onInstalled.addListener(() => { void reconcileAllAlarms(); });
chrome.runtime.onStartup.addListener(() => { void reconcileAllAlarms(); });
chrome.permissions.onRemoved.addListener(() => { void reconcileAllAlarms(); });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM) {
    void settings().then((config) => {
      if (config.enabled) beginScan();
    });
  } else if (alarm.name === EXPLORE_ALARM) {
    void exploreSettings().then((config) => {
      if (config.enabled) beginExplore({ mode: config.mode, maxKeywords: config.maxKeywords });
    });
  }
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
  if (message?.type === 'explore-settings-changed') {
    void reconcileExploreAlarm().then(() => sendResponse({ ok: true })).catch((error) =>
      sendResponse({ ok: false, error: errorText(error) }));
    return true;
  }
  if (message?.type === 'market-scan') {
    const activePage = message.activePage;
    if (activePage && (!Number.isInteger(activePage.tabId) || !parseMarketPage(activePage.url))) {
      sendResponse({ ok: false, error: '当前页不是支持的闲鱼搜索或同行主页。' });
      return false;
    }
    sendResponse(beginScan(activePage));
    return false;
  }
  if (message?.type === 'explore-start') {
    sendResponse(beginExplore({ mode: message.mode, maxKeywords: message.maxKeywords }));
    return false;
  }
  if (message?.type === 'explore-stop') {
    sendResponse(requestStopExplore());
    return false;
  }
  return false;
});

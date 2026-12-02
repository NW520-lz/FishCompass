import {
  MARKET_ORIGINS, MARKET_SETTINGS, MARKET_STATUS, MAX_SELLERS, listingUrl,
  marketPageUrl, parseKeywords, parseMarketPage, sampleItems,
} from './market.mjs';
import { createWorkbenchClient, DEFAULT_API_BASE } from './workbench.mjs';
import { enableKeywordFinder } from './keyword-popup.mjs';
import { enableDiscoveryPopup } from './discovery-popup.mjs';

const find = (id) => document.getElementById(id);
const keywords = find('market-keywords');
const enabled = find('market-enabled');
const sources = find('market-source');
const sort = find('market-sort');
const board = find('market-board');
const more = find('market-more');
const scanStatus = find('market-scan-status');
const boardStatus = find('market-board-status');
const current = find('market-current');
const sellerInput = find('market-seller');
const sellerList = find('market-sellers');
const formatter = new Intl.DateTimeFormat('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
let config = { enabled: false, keywords: [], sellers: [] };
let refreshVersion = 0;
let activePage = null;

const node = (tag, content, className) => {
  const element = document.createElement(tag);
  if (content) element.textContent = content;
  if (className) element.className = className;
  return element;
};

function link(url, title) {
  const anchor = node('a', title);
  anchor.href = url;
  anchor.target = '_blank';
  anchor.rel = 'noopener noreferrer';
  return anchor;
}

function button(label, action) {
  const element = node('button', label, 'btn btn-ghost btn-xs');
  element.type = 'button';
  element.addEventListener('click', async () => {
    element.disabled = true;
    try {
      await action();
    } catch (error) {
      scanStatus.textContent = error.message;
    } finally {
      element.disabled = false;
    }
  });
  return element;
}

async function client() {
  const { apiBase } = await chrome.storage.local.get('apiBase');
  return createWorkbenchClient(apiBase || DEFAULT_API_BASE);
}

async function callWorker(message) {
  const result = await chrome.runtime.sendMessage(message);
  if (!result?.ok) throw new Error(result?.error || '采集后台未响应，请重新打开插件。');
}

async function permissions() {
  if (!await chrome.permissions.request({ origins: MARKET_ORIGINS })) {
    throw new Error('授予闲鱼站点权限后即可自动采集。');
  }
}

async function storeConfig(next) {
  await chrome.storage.local.set({ [MARKET_SETTINGS]: next });
  config = next;
  renderSellers();
  await callWorker({ type: 'market-settings-changed' });
}

async function addMonitorKeyword(word) {
  const next = parseKeywords([...config.keywords, word].join('\n'));
  const edited = parseKeywords(`${keywords.value}\n${word}`);
  await storeConfig({ ...config, keywords: next });
  keywords.value = edited.join('\n');
}

enableKeywordFinder({
  client,
  searchSeed() {
    const page = parseMarketPage(activePage?.url);
    return page?.kind === 'search' ? page.key : '';
  },
  monitorKeywords: () => config.keywords,
  addKeyword: addMonitorKeyword,
});

enableDiscoveryPopup({
  client,
  permissions,
  callWorker,
  monitorKeywords: () => config.keywords,
  addKeyword: addMonitorKeyword,
});

function renderSellers() {
  sellerList.replaceChildren(...config.sellers.map((key) => {
    const row = node('li');
    row.append(
      link(marketPageUrl({ kind: 'seller', key }), `同行 ${key}`),
      button('取消关注', async () => {
        await storeConfig({ ...config, sellers: config.sellers.filter((id) => id !== key) });
      }),
    );
    return row;
  }));
}

async function followSeller(key) {
  if (config.sellers.includes(key)) {
    scanStatus.textContent = '已关注这位同行。';
    return;
  }
  if (config.sellers.length >= MAX_SELLERS) throw new Error(`最多关注 ${MAX_SELLERS} 个同行。`);
  await storeConfig({ ...config, sellers: [...config.sellers, key] });
  scanStatus.textContent = '已关注，可立即扫描或启用定时采集。';
}

async function makeDraft(item, model, feedback) {
  const api = await client();
  const offer = await api.getModelOffer(model.id);
  if (!offer.offer_complete) {
    feedback.replaceChildren('先为该模型补全交付方案。', link(`${api.apiBase}/models`, '打开模型设置'));
    return;
  }
  const { job_id: jobId } = await api.generateDraft(model.id, {
    offer_revision_id: offer.offer_revision_id,
    evidence_run_id: item.evidence_run_id,
    angle: '参考同行样本价格带。围绕我方已确认的交付内容、计费方式和售后编写上架内容。',
  });
  feedback.replaceChildren('草稿任务已提交。', link(`${api.apiBase}/drafts`, '打开草稿工作台'));
  for (let attempt = 0; attempt < 12; attempt += 1) {
    await new Promise((resolve) => setTimeout(resolve, 600));
    const job = await api.getJob(jobId);
    if (job.status === 'succeeded') {
      feedback.replaceChildren('草稿已生成。', link(`${api.apiBase}/drafts`, '查看草稿'));
      return;
    }
    if (job.status === 'failed') throw new Error(job.error?.message || '草稿生成失败。');
  }
}

function renderOpportunity(item) {
  const row = node('li', '', 'market-item');
  row.append(link(listingUrl(item.item_id), item.title));
  const price = item.price_fen == null ? '标价未显示' : `¥${(item.price_fen / 100).toFixed(2)}`;
  const wants = item.want_count == null ? '想要未显示' : `${item.want_count} 人想要`;
  const delta = item.want_delta_24h == null ? '' : ` · 近 24 小时观测 +${item.want_delta_24h}`;
  const views = item.view_count == null ? '' : ` · ${item.view_count} 浏览`;
  row.append(
    node('p', `${price} · ${wants}${views}${delta}`, 'market-metrics'),
    node('p', `首见 ${formatter.format(new Date(item.first_seen_at))} · 采样 ${formatter.format(new Date(item.observed_at))}`, 'market-meta'),
  );
  const earlier = [
    ['标价', item.price_observed_at], ['想要数', item.want_observed_at], ['浏览量', item.view_observed_at],
  ].filter(([, at]) => at && at !== item.observed_at);
  if (earlier.length) row.append(node('p', earlier.map(([name, at]) =>
    `${name}观测于 ${formatter.format(new Date(at))}`).join(' · '), 'market-meta'));

  const actions = node('div', '', 'market-actions');
  const feedback = node('p', '', 'inline-note');
  if (item.seller_id) {
    actions.append(
      link(marketPageUrl({ kind: 'seller', key: item.seller_id }), '看同行在售'),
      button('关注同行', () => followSeller(item.seller_id)),
    );
  }
  for (const model of item.models) {
    actions.append(button(`生成 ${model.name} 草稿`, async () => {
      feedback.textContent = '正在读取交付方案…';
      try {
        await makeDraft(item, model, feedback);
      } catch (error) {
        feedback.textContent = error.message;
      }
    }));
  }
  if (!item.models.length) {
    actions.append(button('查看模型目录', async () => {
      const api = await client();
      await chrome.tabs.create({ url: `${api.apiBase}/models` });
    }));
  }
  row.append(actions, feedback);
  return row;
}

async function refreshBoard({ append = false } = {}) {
  const version = ++refreshVersion;
  const selected = sources.value;
  const offset = append ? board.children.length : 0;
  boardStatus.textContent = '正在读取榜单…';
  more.hidden = true;
  try {
    const api = await client();
    const request = { source: selected, sort: sort.value, limit: 30, offset };
    let data = await api.marketOpportunities(request);
    if (!data.coverage && data.items.length === 30 && !append) {
      data = await api.marketOpportunities({ ...request, limit: 100 });
    }
    if (version !== refreshVersion) return;
    sources.replaceChildren(new Option('全部来源', ''), ...data.sources.map(({ source }) => {
      const [kind, ...parts] = source.split(':');
      return new Option(kind === 'browser-seller' ? `同行 · ${parts.join(':')}` : parts.join(':'), source);
    }));
    if (selected && !data.sources.some(({ source }) => source === selected)) {
      await refreshBoard();
      return;
    }
    sources.value = selected;
    const rows = data.items.map(renderOpportunity);
    if (append) board.append(...rows);
    else board.replaceChildren(...rows);
    const coverage = data.coverage;
    more.hidden = !coverage || board.children.length >= coverage.total;
    boardStatus.textContent = !board.children.length
      ? '暂无同行样本。可扫描关键词或采集当前闲鱼列表。'
      : coverage
        ? `显示 ${board.children.length}/${coverage.total} 条 · 标价 ${coverage.priced} · 想要 ${coverage.with_wants} · 浏览 ${coverage.with_views} · 卖家 ${coverage.with_seller}`
        : `显示 ${board.children.length} 条 · 热度来自闲鱼公开指标`;
  } catch (error) {
    if (version === refreshVersion) boardStatus.textContent = error.message;
  }
}

function renderStatus(value) {
  if (!value) return;
  const expired = value.state === 'running' && Date.now() - Date.parse(value.updatedAt) > 5 * 60_000;
  scanStatus.textContent = expired
    ? '上一轮采集中断，可重新扫描。'
    : [value.message, ...(value.failures || [])].join(' ');
}

async function scanNow(page) {
  await permissions();
  await callWorker({ type: 'market-scan', activePage: page });
  scanStatus.textContent = '扫描已启动，可以关闭弹窗。';
}

function bind(id, action) {
  find(id).addEventListener('click', async ({ currentTarget }) => {
    currentTarget.disabled = true;
    try {
      await action();
    } catch (error) {
      scanStatus.textContent = error.message;
    } finally {
      currentTarget.disabled = false;
    }
  });
}

bind('market-refresh', refreshBoard);
bind('market-more', () => refreshBoard({ append: true }));
bind('market-save', async () => {
  const terms = parseKeywords(keywords.value);
  if (enabled.checked) await permissions();
  const starting = enabled.checked && !config.enabled;
  await storeConfig({ ...config, enabled: enabled.checked, keywords: terms });
  if (starting && (terms.length || config.sellers.length || activePage)) {
    await callWorker({ type: 'market-scan', activePage: terms.length || config.sellers.length ? null : activePage });
    scanStatus.textContent = '自动采集已开启，正在扫描。';
  } else {
    scanStatus.textContent = '采集设置已保存。';
  }
});
bind('market-scan', () => scanNow(null));
bind('market-current', () => scanNow(activePage));
bind('market-follow', async () => {
  const page = parseMarketPage(sellerInput.value);
  if (page?.kind !== 'seller') throw new Error('请粘贴闲鱼卖家主页链接。');
  await followSeller(page.key);
  sellerInput.value = '';
});
sort.addEventListener('change', refreshBoard);
sources.addEventListener('change', refreshBoard);

chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== 'local') return;
  if (changes[MARKET_STATUS]) {
    const value = changes[MARKET_STATUS].newValue;
    renderStatus(value);
    if (['done', 'warning'].includes(value?.state)) void refreshBoard();
  }
  if (changes.marketLastAutoPage || changes.apiBase) void refreshBoard();
});

async function initialize() {
  const [stored, [tab]] = await Promise.all([
    chrome.storage.local.get([MARKET_SETTINGS, MARKET_STATUS]),
    chrome.tabs.query({ active: true, currentWindow: true }),
  ]);
  config = { ...config, ...stored[MARKET_SETTINGS] };
  enabled.checked = config.enabled;
  keywords.value = config.keywords.join('\n');
  renderSellers();
  renderStatus(stored[MARKET_STATUS]);
  const context = parseMarketPage(tab?.url);
  if (context && Number.isInteger(tab.id)) {
    activePage = { url: tab.url, tabId: tab.id };
    current.hidden = false;
    if (context.kind === 'seller') sellerInput.value = marketPageUrl(context);
  }
  await refreshBoard();
}

export async function saveCurrentMarketPage(result, api) {
  const probe = await api.marketOpportunities({ limit: 1 });
  const items = sampleItems(result.items).slice(0, probe.coverage ? undefined : 50);
  if (!items.length) throw new Error('此页没有可保存的在售商品。');
  const saved = await api.saveMarketSample({ page_url: result.url, observed_at: new Date().toISOString(), items });
  await refreshBoard();
  return saved;
}

initialize().catch((error) => { boardStatus.textContent = error.message; });

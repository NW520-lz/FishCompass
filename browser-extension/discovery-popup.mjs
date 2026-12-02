import {
  EXPLORE_SETTINGS,
  EXPLORE_STATUS,
  listingUrl,
  normalizeExploreSettings,
} from './market.mjs';

const EXPIRE_MS = 10 * 60_000;

function el(tag, text = '', className = '') {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function safeHref(rawUrl, fallbackItemId) {
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol === 'https:' || parsed.protocol === 'http:') {
      return parsed.toString();
    }
  } catch {
    // Fall back to canonical goofish item URL
  }
  return fallbackItemId ? listingUrl(fallbackItemId) : 'https://www.goofish.com/';
}

function externalLink(href, label) {
  const anchor = el('a', label);
  anchor.href = href;
  anchor.target = '_blank';
  anchor.rel = 'noopener noreferrer';
  return anchor;
}

function formatInt(value) {
  return value == null ? '—' : Number(value).toLocaleString('zh-CN');
}

function formatFen(priceFen) {
  return priceFen == null ? '标价未显' : `¥${(Number(priceFen) / 100).toFixed(2)}`;
}

function mapCategoryForModelCreate(category) {
  return category === 'video_generation' || category === 'image_generation'
    ? 'video_generation'
    : 'llm';
}

function normalizedWord(word) {
  return String(word || '').normalize('NFKC').trim().replace(/\s+/g, ' ').toLowerCase();
}

function makeBadge(label, tone = '') {
  const badge = el('span', label, 'badge');
  if (tone) badge.dataset.tone = tone;
  return badge;
}

export function enableDiscoveryPopup({
  client,
  permissions,
  callWorker,
  monitorKeywords,
  addKeyword,
}) {
  const find = (id) => document.getElementById(id);
  const tabDiscovery = find('tab-discovery');
  const tabMarket = find('tab-market');
  const discoveryPanel = find('discovery-panel');
  const marketPanel = find('market-panel');

  if (!discoveryPanel) return { refreshDiscovery: async () => {} };

  const modeSelect = find('discovery-mode');
  const startButton = find('discovery-start');
  const stopButton = find('discovery-stop');
  const autoEnabled = find('discovery-auto-enabled');
  const exploreStatusEl = find('discovery-explore-status');
  const summaryEl = find('discovery-summary');
  const boardStatusEl = find('discovery-board-status');
  const listEl = find('discovery-list');
  const refreshButton = find('discovery-refresh');
  const openFullButton = find('discovery-open-full');
  const subtabButtons = Array.from(discoveryPanel.querySelectorAll('.subtab-pill'));

  let exploreConfig = normalizeExploreSettings({});
  let latestDiscovery = null;
  let activeSubtab = 'models';
  let refreshVersion = 0;

  // Top-level tab switching (商机探索 / 同行机会)
  function selectMainTab(tab) {
    const isDiscovery = tab === 'discovery';
    if (tabDiscovery) tabDiscovery.setAttribute('aria-selected', String(isDiscovery));
    if (tabMarket) tabMarket.setAttribute('aria-selected', String(!isDiscovery));
    discoveryPanel.hidden = !isDiscovery;
    if (marketPanel) marketPanel.hidden = isDiscovery;
  }

  tabDiscovery?.addEventListener('click', () => selectMainTab('discovery'));
  tabMarket?.addEventListener('click', () => selectMainTab('market'));

  // Sub-tab switching (模型热度榜 / AI 商业模式 / 增速最快)
  function selectSubtab(name) {
    activeSubtab = name;
    for (const btn of subtabButtons) {
      btn.setAttribute('aria-selected', String(btn.dataset.subtab === name));
    }
    renderActiveSubtab();
  }

  for (const btn of subtabButtons) {
    btn.addEventListener('click', () => selectSubtab(btn.dataset.subtab || 'models'));
  }

  function renderExploreStatus(status) {
    if (!status) {
      exploreStatusEl.hidden = true;
      exploreStatusEl.textContent = '';
      stopButton.hidden = true;
      startButton.disabled = false;
      return;
    }

    const updatedMs = status.updatedAt ? Date.parse(status.updatedAt) : NaN;
    const expired =
      status.state === 'running' &&
      Number.isFinite(updatedMs) &&
      Date.now() - updatedMs > EXPIRE_MS;
    const isRunning = status.state === 'running' && !expired;

    stopButton.hidden = !isRunning;
    stopButton.disabled = false;
    startButton.disabled = isRunning;

    const state = expired ? 'warning' : (status.state || 'info');
    exploreStatusEl.dataset.state = state;

    if (expired) {
      exploreStatusEl.textContent = '上一轮自动探索超时中断，可重新启动。';
    } else if (isRunning) {
      const progress =
        status.totalKeywords > 0
          ? `(${status.progressIndex ?? 0}/${status.totalKeywords})`
          : '';
      const kw = status.currentKeyword ? ` · 当前词「${status.currentKeyword}」` : '';
      const counts = ` · 已保存 ${status.itemsSaved ?? 0} 条 / 详情 ${status.detailsRead ?? 0} 条`;
      exploreStatusEl.textContent =
        status.message && !status.currentKeyword
          ? status.message
          : `自动探索中 ${progress}${kw}${counts}`;
    } else {
      const parts = [status.message, ...(status.failures || [])].filter(Boolean);
      exploreStatusEl.textContent =
        parts.join(' ') ||
        `已完成探索：扫描 ${status.keywordsScanned ?? 0} 词，保存 ${status.itemsSaved ?? 0} 条。`;
    }
    exploreStatusEl.hidden = false;
  }

  async function saveExploreConfig(nextRaw) {
    const next = normalizeExploreSettings(nextRaw);
    await chrome.storage.local.set({ [EXPLORE_SETTINGS]: next });
    exploreConfig = next;
    modeSelect.value = next.mode;
    autoEnabled.checked = next.enabled;
    await callWorker({ type: 'explore-settings-changed' });
  }

  function renderModelsList(models) {
    const items = (models || []).slice(0, 6);
    if (items.length === 0) {
      boardStatusEl.textContent = '暂无 AI 模型热度样本，请点击「开始自动探索商机」采样闲鱼市场。';
      listEl.replaceChildren();
      return;
    }
    boardStatusEl.textContent = `展示热度前 ${items.length} 个 AI 模型（共识别 ${models.length} 个）`;

    const cards = items.map((model) => {
      const card = el('li', '', 'discovery-card');
      const head = el('div', '', 'discovery-card-head');
      const title = el('div', model.model_name, 'discovery-card-title');
      const badges = el('div', '', 'discovery-card-badges');

      if (model.status === 'connected') {
        badges.append(makeBadge('已接入'));
      } else if (model.status === 'monitored') {
        badges.append(makeBadge('已监控', 'muted'));
      } else {
        badges.append(makeBadge('未监控新机会', 'warn'));
      }
      head.append(title, badges);

      const metrics = el('div', '', 'discovery-card-metrics');
      metrics.append(`总想要 ${formatInt(model.want_total)}`);
      if (model.want_delta_24h_total > 0) {
        metrics.append(' · ', el('span', `+${formatInt(model.want_delta_24h_total)} (24h)`, 'discovery-delta'));
      }
      metrics.append(
        ` · 中位 ${formatFen(model.price_p50_fen)} · ${formatInt(model.item_count)} 条/${formatInt(model.seller_count)} 卖家`
      );

      const actions = el('div', '', 'discovery-card-actions');
      const feedback = el('p', '', 'inline-note');

      if (model.status === 'unmonitored') {
        const addModelBtn = el('button', '加入模型库', 'btn btn-ghost btn-xs');
        addModelBtn.type = 'button';
        addModelBtn.addEventListener('click', async () => {
          addModelBtn.disabled = true;
          feedback.textContent = '正在加入模型库…';
          try {
            const api = await client();
            const keywords =
              Array.isArray(model.suggested_keywords) && model.suggested_keywords.length > 0
                ? model.suggested_keywords.slice(0, 5)
                : [model.model_name];
            await api.createModel({
              name: model.model_name,
              category: mapCategoryForModelCreate(model.category),
              aliases: [],
              keywords,
              monitoring_enabled: true,
              integration_status: 'not_connected',
            });
            feedback.textContent = `已加入模型库：${model.model_name}`;
            feedback.dataset.tone = 'success';
            await refreshDiscovery();
          } catch (error) {
            feedback.textContent = error instanceof Error ? error.message : String(error);
            feedback.dataset.error = 'true';
            addModelBtn.disabled = false;
          }
        });
        actions.append(addModelBtn);
      }

      const seedWord = model.suggested_keywords?.[0] || model.model_name;
      const addKwBtn = el('button', '', 'btn btn-ghost btn-xs');
      addKwBtn.type = 'button';
      const syncKwBtn = () => {
        const exists = monitorKeywords().some(
          (word) => normalizedWord(word) === normalizedWord(seedWord)
        );
        addKwBtn.disabled = exists;
        addKwBtn.textContent = exists ? '已加监控词' : '加监控词';
      };
      syncKwBtn();
      addKwBtn.addEventListener('click', async () => {
        addKwBtn.disabled = true;
        try {
          await addKeyword(seedWord);
          feedback.textContent = `已加入监控词：${seedWord}`;
          feedback.dataset.tone = 'success';
          delete feedback.dataset.error;
        } catch (error) {
          feedback.textContent = error instanceof Error ? error.message : String(error);
          feedback.dataset.error = 'true';
        } finally {
          syncKwBtn();
        }
      });
      actions.append(addKwBtn);

      card.append(head, metrics, actions, feedback);
      return card;
    });

    listEl.replaceChildren(...cards);
  }

  function renderBusinessModelsList(buckets, recommendations) {
    const items = buckets || [];
    if (items.length === 0) {
      boardStatusEl.textContent = '暂无 AI 商业模式样本，可选择「仅探 AI 商业模式」启动探索。';
      listEl.replaceChildren();
      return;
    }
    boardStatusEl.textContent = `共拆解 ${items.length} 类 AI 变现模式（高风险项已标红预警）`;

    const recByKey = new Map(
      (recommendations || []).map((rec) => [rec.business_model_key, rec])
    );

    const cards = items.map((bucket) => {
      const card = el('li', '', 'discovery-card');
      card.dataset.risk = bucket.risk_level || 'low';

      const head = el('div', '', 'discovery-card-head');
      const title = el('div', bucket.label || bucket.key, 'discovery-card-title');
      const badges = el('div', '', 'discovery-card-badges');
      if (bucket.risk_level === 'high') {
        badges.append(makeBadge('高风险预警', 'error'));
      } else if (bucket.risk_level === 'medium') {
        badges.append(makeBadge('注意合规', 'warn'));
      } else {
        badges.append(makeBadge('合规可行'));
      }
      head.append(title, badges);

      const metrics = el('div', '', 'discovery-card-metrics');
      metrics.append(`${formatInt(bucket.item_count)} 条 · 想要 ${formatInt(bucket.want_total)}`);
      if (bucket.want_delta_24h_total > 0) {
        metrics.append(' ', el('span', `+${formatInt(bucket.want_delta_24h_total)}`, 'discovery-delta'));
      }
      const sharePct =
        bucket.share_ratio == null ? '' : ` · 占比 ${Math.round(bucket.share_ratio * 100)}%`;
      metrics.append(` · 中位 ${formatFen(bucket.price_p50_fen)}${sharePct}`);

      const shareTrack = el('div', '', 'discovery-share-track');
      const shareFill = el('div', '', 'discovery-share-fill');
      const pct = Math.max(0, Math.min(100, Math.round((bucket.share_ratio || 0) * 100)));
      shareFill.style.width = `${pct}%`;
      shareTrack.append(shareFill);

      const rec = recByKey.get(bucket.key);
      let noteText = bucket.description || '';
      if (bucket.risk_level === 'high') {
        noteText = bucket.risk_note || '涉及账号/拼车违规风险，不建议作为拓展方向。';
      } else if (rec?.suggested_entry) {
        noteText = `拓展建议：${rec.suggested_entry}`;
      }
      const note = el('div', noteText, 'discovery-card-note');

      card.append(head, metrics, shareTrack, note);
      return card;
    });

    listEl.replaceChildren(...cards);
  }

  function renderRisingList(listings) {
    const items = (listings || []).slice(0, 6);
    if (items.length === 0) {
      boardStatusEl.textContent = '暂无增速飙升或黑马商品，多次采样后可自动追踪 24h 增量。';
      listEl.replaceChildren();
      return;
    }
    boardStatusEl.textContent = `展示增速前 ${items.length} 条商品（点击标题可直达闲鱼原页）`;

    const cards = items.map((item) => {
      const card = el('li', '', 'discovery-card');
      if (item.business_model === 'account_sharing') {
        card.dataset.risk = 'high';
      }

      const head = el('div', '', 'discovery-card-head');
      const titleWrap = el('div', '', 'discovery-card-title');
      titleWrap.append(
        externalLink(safeHref(item.listing_url, item.item_id), item.title || `商品 ${item.item_id}`)
      );

      const badges = el('div', '', 'discovery-card-badges');
      if (item.signal_tag) {
        const tone =
          item.signal_tag === '24h飙升'
            ? 'warn'
            : item.signal_tag === '新起量黑马'
              ? ''
              : 'muted';
        badges.append(makeBadge(item.signal_tag, tone));
      }
      head.append(titleWrap, badges);

      const metrics = el('div', '', 'discovery-card-metrics');
      metrics.append(
        `${formatFen(item.price_fen)} · ${item.want_count == null ? '想要未显' : `${formatInt(item.want_count)} 想要`}`
      );
      if (item.want_delta_24h != null && item.want_delta_24h > 0) {
        metrics.append(' · ', el('span', `+${formatInt(item.want_delta_24h)} (24h)`, 'discovery-delta'));
      }
      if (item.view_count != null) {
        metrics.append(` · ${formatInt(item.view_count)} 浏览`);
      }

      const metaBits = [];
      if (item.business_model_label) metaBits.push(item.business_model_label);
      if (Array.isArray(item.detected_models) && item.detected_models.length > 0) {
        metaBits.push(`模型：${item.detected_models.slice(0, 3).join(' / ')}`);
      }
      const note = el('div', metaBits.join(' · '), 'discovery-card-note');

      card.append(head, metrics, note);
      return card;
    });

    listEl.replaceChildren(...cards);
  }

  function renderActiveSubtab() {
    if (!latestDiscovery) return;
    if (activeSubtab === 'business') {
      renderBusinessModelsList(
        latestDiscovery.business_models,
        latestDiscovery.recommended_services_to_expand
      );
    } else if (activeSubtab === 'rising') {
      renderRisingList(latestDiscovery.rising_listings);
    } else {
      renderModelsList(latestDiscovery.model_heat_board);
    }
  }

  async function refreshDiscovery() {
    const version = ++refreshVersion;
    boardStatusEl.textContent = '正在读取商机雷达…';
    try {
      const api = await client();
      const data = await api.opportunityDiscovery(7);
      if (version !== refreshVersion) return;
      latestDiscovery = data;
      const summary = data.summary || {};
      summaryEl.textContent =
        `样本 ${formatInt(summary.total_items)} · 识别模型 ${formatInt(summary.detected_models_count)} · 新机会模型 ${formatInt(summary.unmonitored_opportunity_models)} · 商业模式 ${formatInt(summary.business_models_count)}`;
      renderActiveSubtab();
    } catch (error) {
      if (version !== refreshVersion) return;
      latestDiscovery = null;
      listEl.replaceChildren();
      boardStatusEl.textContent =
        error?.status === 404 || error?.status === 405
          ? '本机 FishCompass 尚未加载商机雷达接口，请重启工作台后重试。'
          : (error instanceof Error ? error.message : String(error));
    }
  }

  // Event bindings
  refreshButton.addEventListener('click', async () => {
    refreshButton.disabled = true;
    try {
      await refreshDiscovery();
    } finally {
      refreshButton.disabled = false;
    }
  });

  openFullButton.addEventListener('click', async () => {
    try {
      const api = await client();
      const url = `${api.apiBase}/discovery`;
      if (chrome?.tabs?.create) {
        await chrome.tabs.create({ url });
      } else {
        window.open(url, '_blank', 'noopener');
      }
    } catch (error) {
      boardStatusEl.textContent = error instanceof Error ? error.message : String(error);
    }
  });

  modeSelect.addEventListener('change', async () => {
    try {
      await saveExploreConfig({ ...exploreConfig, mode: modeSelect.value });
    } catch (error) {
      renderExploreStatus({
        state: 'error',
        message: error instanceof Error ? error.message : String(error),
      });
    }
  });

  autoEnabled.addEventListener('change', async () => {
    const targetEnabled = autoEnabled.checked;
    autoEnabled.disabled = true;
    try {
      if (targetEnabled) {
        await permissions();
      }
      await saveExploreConfig({
        ...exploreConfig,
        enabled: targetEnabled,
        mode: modeSelect.value,
      });
      renderExploreStatus({
        state: 'done',
        message: targetEnabled
          ? '已开启每 6 小时自动巡航探索商机。'
          : '已关闭定时巡航探索，仍可随时手动启动。',
      });
    } catch (error) {
      autoEnabled.checked = !targetEnabled;
      renderExploreStatus({
        state: 'error',
        message: error instanceof Error ? error.message : String(error),
      });
    } finally {
      autoEnabled.disabled = false;
    }
  });

  startButton.addEventListener('click', async () => {
    startButton.disabled = true;
    try {
      await permissions();
      const mode = modeSelect.value;
      const maxKeywords = exploreConfig.maxKeywords || 6;
      await chrome.storage.local.set({
        [EXPLORE_SETTINGS]: normalizeExploreSettings({ ...exploreConfig, mode, maxKeywords }),
      });
      exploreConfig = normalizeExploreSettings({ ...exploreConfig, mode, maxKeywords });
      await callWorker({ type: 'explore-start', mode, maxKeywords });
      renderExploreStatus({
        state: 'running',
        mode,
        progressIndex: 0,
        totalKeywords: maxKeywords,
        itemsSaved: 0,
        detailsRead: 0,
        message: '商机探索已启动，正在获取探索词计划…',
        updatedAt: new Date().toISOString(),
      });
    } catch (error) {
      startButton.disabled = false;
      renderExploreStatus({
        state: 'error',
        message: error instanceof Error ? error.message : String(error),
      });
    }
  });

  stopButton.addEventListener('click', async () => {
    stopButton.disabled = true;
    try {
      await callWorker({ type: 'explore-stop' });
      renderExploreStatus({
        state: 'stopped',
        message: '已请求停止探索，当前步骤完成后将安全结束…',
        updatedAt: new Date().toISOString(),
      });
    } catch (error) {
      stopButton.disabled = false;
      renderExploreStatus({
        state: 'error',
        message: error instanceof Error ? error.message : String(error),
      });
    }
  });

  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== 'local') return;
    if (changes[EXPLORE_STATUS]) {
      const value = changes[EXPLORE_STATUS].newValue;
      renderExploreStatus(value);
      if (['done', 'warning', 'stopped'].includes(value?.state)) {
        void refreshDiscovery();
      }
    }
    if (changes[EXPLORE_SETTINGS]?.newValue) {
      exploreConfig = normalizeExploreSettings(changes[EXPLORE_SETTINGS].newValue);
      modeSelect.value = exploreConfig.mode;
      autoEnabled.checked = exploreConfig.enabled;
    }
    if (changes.apiBase) {
      void refreshDiscovery();
    }
  });

  async function init() {
    const stored = await chrome.storage.local.get([EXPLORE_SETTINGS, EXPLORE_STATUS]);
    exploreConfig = normalizeExploreSettings(stored[EXPLORE_SETTINGS]);
    modeSelect.value = exploreConfig.mode;
    autoEnabled.checked = exploreConfig.enabled;
    renderExploreStatus(stored[EXPLORE_STATUS]);
    await refreshDiscovery();
  }

  init().catch((error) => {
    boardStatusEl.textContent = error instanceof Error ? error.message : String(error);
  });

  return { refreshDiscovery };
}

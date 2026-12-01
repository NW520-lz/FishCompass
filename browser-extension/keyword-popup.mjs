import { listingUrl, marketPageUrl } from './market.mjs';

export function enableKeywordFinder({ client, searchSeed, monitorKeywords, addKeyword }) {
  const form = document.querySelector('#keyword-form');
  const need = document.querySelector('#keyword-need');
  const status = document.querySelector('#keyword-status');
  const results = document.querySelector('#keyword-results');
  const submit = form.querySelector('button[type="submit"]');
  const normalized = (word) => word.normalize('NFKC').trim().replace(/\s+/g, ' ').toLowerCase();
  let adding = false;

  function link(href, label) {
    const anchor = document.createElement('a');
    anchor.href = href;
    anchor.target = '_blank';
    anchor.rel = 'noopener noreferrer';
    anchor.textContent = label;
    return anchor;
  }

  function render(row) {
    const item = document.createElement('li');
    item.className = 'market-item';
    const search = link(marketPageUrl({ kind: 'search', key: row.keyword }), row.keyword);
    search.title = '打开闲鱼搜索';
    const evidence = document.createElement('p');
    evidence.className = 'market-meta';
    evidence.textContent = row.item_count
      ? `${row.kind === 'core' ? '相关样本' : '样本出现'} ${row.item_count} 条${row.known_seller_count ? ` · ${row.known_seller_count} 名卖家可识别` : ''}`
      : '候选搜索词 · 待实搜';

    const actions = document.createElement('div');
    actions.className = 'market-actions';
    const add = document.createElement('button');
    add.className = 'btn btn-ghost btn-xs';
    add.type = 'button';
    const isMonitored = () => monitorKeywords().some((word) => normalized(word) === normalized(row.keyword));
    const refresh = () => {
      add.disabled = isMonitored();
      add.textContent = add.disabled ? '已加入监控' : '加入监控';
    };
    refresh();
    add.addEventListener('click', async () => {
      if (adding) return;
      adding = true;
      add.disabled = true;
      try {
        await addKeyword(row.keyword);
        status.textContent = `已加入监控：${row.keyword}`;
      } catch (error) {
        status.textContent = error.message;
      } finally {
        adding = false;
        refresh();
      }
    });
    actions.append(add);
    if (row.examples.length) {
      const example = row.examples[0];
      const source = link(listingUrl(example.item_id), '查看同行出处');
      source.title = example.title;
      actions.append(source);
    }
    item.append(search, evidence, actions);
    return item;
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (submit.disabled) return;
    submit.disabled = true;
    status.textContent = '正在查找适合搜索的词…';
    results.replaceChildren();
    try {
      const result = await (await client()).keywordSuggestions(need.value.trim(), searchSeed());
      const context = result.topic ? `「${result.topic}」` : '近期同行';
      status.textContent = result.items.length
        ? `${context} · 近 ${result.window_days} 天匹配 ${result.sample_count} 条样本。点击词可直接搜索。`
        : '还没有可提取的词。写下想卖的服务，或先采集一个相关搜索页。';
      results.replaceChildren(...result.items.map(render));
    } catch (error) {
      status.textContent = error.status === 404 || error.status === 405
        ? '当前工作台缺少找词接口，请重启 FishCompass 后重试。'
        : error.message;
    } finally {
      submit.disabled = false;
    }
  });
}

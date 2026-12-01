export const MARKET_ORIGINS = [
  'https://www.goofish.com/*',
  'https://goofish.com/*',
  'https://m.goofish.com/*',
];
export const MARKET_SETTINGS = 'marketSettings';
export const MARKET_STATUS = 'marketStatus';
export const MAX_KEYWORDS = 6;
export const MAX_SELLERS = 4;
export const MAX_MARKET_ITEMS = 120;
const HOSTS = new Set(MARKET_ORIGINS.map((origin) => new URL(origin).hostname));

export function parseMarketPage(value) {
  try {
    const url = new URL(value);
    if (url.protocol !== 'https:' || !HOSTS.has(url.hostname) || url.port || url.username || url.password) {
      return null;
    }
    const path = url.pathname.replace(/\/+$/, '');
    if (path === '/search') {
      const terms = url.searchParams.getAll('q');
      const keyword = terms[0]?.trim().normalize('NFKC').replace(/\s+/g, ' ');
      if (terms.length === 1 && keyword && keyword.length <= 100) return { kind: 'search', key: keyword };
    }
    if (path === '/seller' || path === '/personal') {
      const ids = url.searchParams.getAll('userId');
      if (ids.length === 1 && /^[a-zA-Z0-9_=-]{1,128}$/.test(ids[0])) return { kind: 'seller', key: ids[0] };
    }
  } catch {
    return null;
  }
  return null;
}

export function marketPageUrl({ kind, key }) {
  return kind === 'search'
    ? `https://www.goofish.com/search?q=${encodeURIComponent(key)}`
    : `https://www.goofish.com/personal?userId=${encodeURIComponent(key)}`;
}

export function listingUrl(itemId) {
  return `https://www.goofish.com/item?id=${encodeURIComponent(itemId)}`;
}

export function parseKeywords(text) {
  const terms = text.split(/[\n，,]+/).map((term) => term.trim().normalize('NFKC').replace(/\s+/g, ' ')).filter(Boolean);
  const unique = [...new Map(terms.map((term) => [term.toLowerCase(), term])).values()];
  if (unique.length > MAX_KEYWORDS || unique.some((term) => term.length > 100)) {
    throw new Error(`最多保存 ${MAX_KEYWORDS} 个关键词，每个最多 100 个字符。`);
  }
  return unique;
}

export function sampleItems(items) {
  const metric = (value) => Number.isSafeInteger(value) && value >= 0 && value <= 10 ** 12 ? value : null;
  return items.filter((item) =>
    /^[1-9][0-9]{0,31}$/.test(item.item_id) && item.title?.trim().length >= 2
      && !/^(已下架|已卖出|已售出|审核中|发布中)$/.test(item.status_hint || '')
  ).slice(0, MAX_MARKET_ITEMS).map((item) => ({
    item_id: item.item_id,
    title: item.title.trim().slice(0, 250),
    seller_id: item.seller_id ?? null,
    price_fen: item.price == null ? null : metric(Math.round(100 * item.price)),
    want_count: metric(item.wants),
    view_count: metric(item.views),
  }));
}

export function detailQueue(cards, prior, max, attempts = {}) {
  const previous = new Map(prior.map((item) => [item.item_id, item]));
  const known = cards.filter((card) => previous.get(card.item_id)?.want_count != null || card.wants != null);
  known.sort((a, b) =>
    (previous.get(b.item_id)?.want_count ?? b.wants) - (previous.get(a.item_id)?.want_count ?? a.wants));
  const recurring = known.slice(0, Math.max(1, Math.floor(max / 3)));
  const picked = new Set(recurring.map((item) => item.item_id));
  const remaining = cards.filter((item) => !picked.has(item.item_id));
  const completeness = (item) => {
    const record = previous.get(item.item_id);
    return [record?.want_count, record?.view_count, record?.price_fen, record?.seller_id]
      .filter((value) => value != null).length;
  };
  remaining.sort((a, b) =>
    (attempts[a.item_id] ?? 0) - (attempts[b.item_id] ?? 0) || completeness(a) - completeness(b));
  return [...recurring, ...remaining].slice(0, max);
}

export function mergeDetail(card, detail) {
  if (!detail || detail.item_id !== card.item_id || detail.evidence?.scope !== 'main') return card;
  return {
    ...card,
    seller_id: detail.seller_id ?? card.seller_id,
    price: detail.price ?? card.price,
    wants: detail.wants ?? card.wants,
    views: detail.views ?? card.views,
  };
}

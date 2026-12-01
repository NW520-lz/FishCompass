export function extractVisiblePage() {
  try {
    const DETAIL_HOSTS = new Set([
      'goofish.com',
      'www.goofish.com',
      'm.goofish.com',
      '2.taobao.com',
    ]);
    const DETAIL_PATHS = new Set(['/item', '/item.htm']);
    const LIST_HOSTS = new Set([
      'goofish.com',
      'www.goofish.com',
      'm.goofish.com',
    ]);
    const LIST_PATH_PREFIXES = ['/personal', '/my-publish', '/seller', '/publish'];
    const IGNORED_TAGS = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'SVG']);
    const BLOCK_TAGS = new Set([
      'DIV', 'SECTION', 'ARTICLE', 'MAIN', 'HEADER', 'FOOTER', 'NAV',
      'UL', 'OL', 'LI', 'P', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'TR', 'BODY',
    ]);
    const HEADING_TAGS = new Set(['H1', 'H2', 'H3', 'H4', 'H5', 'H6']);
    const STRIKE_TAGS = new Set(['DEL', 'S', 'STRIKE']);

    const EXCLUDED_ATTR_RE = /(?:recommend|guess|comment|similar)/i;
    const EXCLUDED_HEADING_RE =
      /^(?:猜你喜欢|相似推荐|同店其他|为你推荐|相关推荐|更多推荐|精选推荐|推荐商品|推荐|全部留言|买家留言|热门评论|留言|评论)(?:\s*[（(]?\d+[）)]?)?$/;
    const LOGO_TITLE_RE =
      /^(?:闲鱼|闲鱼网页版|闲鱼首页|goofish|淘宝|二手交易|登录|注册)$/i;
    const NON_PRIMARY_PRICE_ATTR_RE =
      /(?:origin|original|old[-_]?price|del[-_]?price|strike|line[-_]?through|coupon|discount|voucher|shipping|freight|postage|express|(?:service|platform|delivery)[-_]?fee|(?:^|[\s_-])fee(?:$|[\s_-]))/i;
    const NON_PRIMARY_PRICE_PREFIX_RE =
      /(?:原价|划线价|参考价|市场价|吊牌价|运费|邮费|快递|配送费|优惠券|满减|立减|领券|券|减|省|抵|红包|补贴)[ \t]*[:：]?[ \t]*$/;
    const PRICE_ELEMENT_RE = /(?:^|[\s_-])(?:(?:sale|item|current|goods)[-_]?)?price(?:$|[\s_-])/i;
    const MAIN_CONTAINER_ATTR_RE =
      /(?:item|detail|product|goods|main)[-_]?(?:main|info|detail|container|content)/i;
    const TITLE_ATTR_RE = /(?:title|subject|desc|name)/i;
    const TITLE_EXCLUDE_ATTR_RE =
      /(?:seller|user|nick|shop|author|avatar|tag|badge|price|stat|meta|status|recommend|comment|logo)/i;
    const CARD_LIST_ATTR_RE = /(?:list|grid|feed|page|personal|profile|tabs)/i;
    const CARD_ITEM_ATTR_RE = /(?:card|item|goods|product|row)/i;

    const COUNT_STR =
      '(?:\\d{1,3}(?:,\\d{3})+|\\d+)(?:\\.\\d+)?(?:[ \\t]*[万千wW])?(?:[ \\t]*\\+)?';
    const PURE_COUNT_RE = new RegExp(`^${COUNT_STR}$`);
    const LINE_TOKEN_RE = new RegExp(
      `([¥￥][ \\t]*\\d[\\d,]*(?:\\.\\d{1,2})?)|` +
      `((?:次|人)浏览量?(?:了)?)|` +
      `(人想要(?:了)?)|` +
      `((?:人收藏|人超赞|人点赞|条留言|条评论|次曝光))|` +
      `((?:浏览量|浏览人数|浏览数|浏览)(?:[ \\t]*[:：])?)|` +
      `((?:想要人数|想要数|想要(?:了)?)(?:[ \\t]*[:：])?)|` +
      `((?:收藏数?|超赞数?|点赞数?|留言数?|评论数?|曝光数?|咨询数?)(?:[ \\t]*[:：])?)|` +
      `(${COUNT_STR})`,
      'g',
    );
    const INVALID_COUNT_PREV_RE = /[A-Za-z0-9._#\-¥￥]/;
    const INVALID_COUNT_NEXT_RE = /[A-Za-z0-9.%元块折天小时分秒年月日件个台套只张]/;

    const getAttr = (node, name) => {
      if (!node) return null;
      if (typeof node.getAttribute === 'function') {
        const val = node.getAttribute(name);
        if (val !== null && val !== undefined) return String(val);
      }
      if (name === 'href' && node.href !== undefined) return String(node.href);
      if (name === 'data-item-id' && node.dataset?.itemId !== undefined) {
        return String(node.dataset.itemId);
      }
      return null;
    };

    const getMeta = (node) =>
      `${node?.id || ''} ${typeof node?.className === 'string' ? node.className : ''}`;

    const getDirectText = (node) =>
      String(node?.innerText ?? node?.textContent ?? '').trim();

    const isIgnoredNode = (node) => {
      if (!node) return true;
      const tag = String(node.tagName || '').toUpperCase();
      if (IGNORED_TAGS.has(tag)) return true;
      if (node.hidden === true) return true;
      if (getAttr(node, 'aria-hidden') === 'true') return true;
      if (node.style?.display === 'none' || node.style?.visibility === 'hidden') return true;
      if (typeof getComputedStyle === 'function' && node.nodeType === 1) {
        const style = getComputedStyle(node);
        if (style.display === 'none' || style.visibility === 'hidden') return true;
      }
      return false;
    };

    const isExcludedContainer = (node) => {
      if (!node) return false;
      const tag = String(node.tagName || '').toUpperCase();
      if (tag === 'BODY' || tag === 'HTML') return false;
      if (EXCLUDED_ATTR_RE.test(getMeta(node))) return true;
      const children = node.children ? Array.from(node.children) : [];
      if (children.length === 0) return false;
      let checked = 0;
      for (const child of children) {
        if (isIgnoredNode(child)) continue;
        const cTag = String(child.tagName || '').toUpperCase();
        const cText = getDirectText(child);
        if (!cText) continue;
        if (HEADING_TAGS.has(cTag) && EXCLUDED_HEADING_RE.test(cText)) {
          return true;
        }
        if (checked === 0 && cText.length <= 20 && (!child.children || child.children.length === 0)) {
          if (EXCLUDED_HEADING_RE.test(cText)) return true;
        }
        checked += 1;
        if (checked >= 2) break;
      }
      return false;
    };

    const isNonPrimaryPriceNode = (node) => {
      if (!node) return false;
      const tag = String(node.tagName || '').toUpperCase();
      if (STRIKE_TAGS.has(tag)) return true;
      const inlineDeco = `${node.style?.textDecoration || ''} ${node.style?.textDecorationLine || ''}`;
      if (/line-through/i.test(inlineDeco)) return true;
      if (typeof getComputedStyle === 'function') {
        try {
          const cs = getComputedStyle(node);
          const compDeco = `${cs?.textDecoration || ''} ${cs?.textDecorationLine || ''}`;
          if (/line-through/i.test(compDeco)) return true;
        } catch {
          // ignore non-DOM nodes
        }
      }
      if (NON_PRIMARY_PRICE_ATTR_RE.test(getMeta(node))) return true;
      return false;
    };

    const normalizeItemId = (raw) => {
      if (typeof raw !== 'string') return null;
      const trimmed = raw.trim();
      if (!/^\d{1,32}$/.test(trimmed)) return null;
      const stripped = trimmed.replace(/^0+/, '');
      return stripped || null;
    };

    const extractItemIdFromUrl = (rawUrl, baseHref) => {
      try {
        const parsed = new URL(rawUrl, baseHref);
        if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null;
        const host = parsed.hostname.toLowerCase();
        const path = (parsed.pathname.replace(/\/+$/, '') || '/').toLowerCase();
        if (!DETAIL_HOSTS.has(host) || !DETAIL_PATHS.has(path)) return null;
        const values = [
          ...new Set([
            ...parsed.searchParams.getAll('id'),
            ...parsed.searchParams.getAll('itemId'),
          ]),
        ];
        if (values.length !== 1) return null;
        const itemId = normalizeItemId(values[0]);
        if (!itemId) return null;
        return { item_id: itemId, url: parsed.href };
      } catch {
        return null;
      }
    };

    const sellerIdFromUrl = (rawUrl, baseHref) => {
      try {
        const parsed = new URL(rawUrl, baseHref);
        if (parsed.protocol !== 'https:' || !LIST_HOSTS.has(parsed.hostname) ||
            (parsed.port && parsed.port !== '443') || parsed.username || parsed.password ||
            !['/personal', '/seller'].includes(parsed.pathname.replace(/\/+$/, ''))) return null;
        const ids = parsed.searchParams.getAll('userId');
        return ids.length === 1 && /^[a-zA-Z0-9_=-]{1,128}$/.test(ids[0]) ? ids[0] : null;
      } catch {
        return null;
      }
    };

    const extractSellerId = (root, pageUrl) => {
      const ids = new Set();
      const visit = (node) => {
        if (isIgnoredNode(node) || isExcludedContainer(node) ||
            ['NAV', 'FOOTER'].includes(node.tagName)) return;
        const explicit = getAttr(node, 'data-seller-id');
        if (/^[a-zA-Z0-9_=-]{1,128}$/.test(explicit || '')) ids.add(explicit);
        const publicUserId = /seller|shopkeeper|user[-_]?info|user[-_]?avatar|nick/i.test(getMeta(node))
          && getAttr(node, 'data-user-id');
        if (/^[a-zA-Z0-9_=-]{1,128}$/.test(publicUserId || '')) ids.add(publicUserId);
        const href = getAttr(node, 'href');
        const linked = href && sellerIdFromUrl(href, pageUrl);
        if (linked) ids.add(linked);
        for (const child of node.children || []) visit(child);
      };
      visit(root);
      return ids.size === 1 ? [...ids][0] : null;
    };

    const parseCount = (raw) => {
      const normalized = String(raw || '').replace(/[,+\s]/g, '');
      const lower = normalized.toLowerCase();
      let multiplier = 1;
      let numPart = lower;
      if (lower.endsWith('万') || lower.endsWith('w')) {
        multiplier = 10000;
        numPart = lower.slice(0, -1);
      } else if (lower.endsWith('千')) {
        multiplier = 1000;
        numPart = lower.slice(0, -1);
      }
      if (!/^\d+(?:\.\d+)?$/.test(numPart)) return null;
      const amount = Number.parseFloat(numPart);
      if (!Number.isFinite(amount) || amount < 0) return null;
      return Math.round(amount * multiplier);
    };

    const collectTextLines = (root, options = {}) => {
      const { skipNonPrimaryPrice = false } = options;
      if (!root || isIgnoredNode(root)) return [];
      const chunks = [];

      const pushText = (text, isBlock) => {
        if (!text) return;
        if (isBlock) {
          chunks.push('\n');
          chunks.push(text);
          chunks.push('\n');
        } else {
          const prev = chunks.length > 0 ? chunks[chunks.length - 1] : '';
          if (
            prev &&
            !prev.endsWith('\n') &&
            !/[¥￥.]$/.test(prev.trim()) &&
            !/^\./.test(text.trim())
          ) {
            chunks.push(' ');
          }
          chunks.push(text);
        }
      };

      const visit = (node, isRoot) => {
        if (!node || isIgnoredNode(node)) return;
        if (!isRoot && isExcludedContainer(node)) return;
        if (skipNonPrimaryPrice && isNonPrimaryPriceNode(node)) return;

        const tag = String(node.tagName || '').toUpperCase();
        const isBlock = BLOCK_TAGS.has(tag);
        const childNodes = node.childNodes ? Array.from(node.childNodes) : null;
        const children = node.children ? Array.from(node.children) : [];

        if (childNodes && childNodes.length > 0) {
          if (isBlock) chunks.push('\n');
          for (const cn of childNodes) {
            if (cn.nodeType === 3) {
              const t = String(cn.nodeValue || '').trim();
              if (t) pushText(t, false);
            } else if (cn.nodeType === 1) {
              visit(cn, false);
            }
          }
          if (isBlock) chunks.push('\n');
          return;
        }

        if (children.length === 0) {
          pushText(getDirectText(node), isBlock);
          return;
        }

        if (isBlock) chunks.push('\n');
        for (const child of children) {
          visit(child, false);
        }
        if (isBlock) chunks.push('\n');
      };

      visit(root, true);
      return chunks
        .join('')
        .split(/\r?\n/)
        .map((line) => line.replace(/[ \t]+/g, ' ').trim())
        .filter(Boolean);
    };

    const pairMetricTokens = (tokens, isAdjacent, makeSnippet) => {
      const used = new Set();
      const result = {
        views: null,
        wants: null,
        evidenceViews: null,
        evidenceWants: null,
      };

      const record = (labelIdx, countIdx) => {
        used.add(labelIdx);
        used.add(countIdx);
        const label = tokens[labelIdx];
        const count = tokens[countIdx];
        if (label.metric === 'views' && result.views === null) {
          result.views = count.value;
          result.evidenceViews = makeSnippet(
            Math.min(labelIdx, countIdx),
            Math.max(labelIdx, countIdx),
          );
        } else if (label.metric === 'wants' && result.wants === null) {
          result.wants = count.value;
          result.evidenceWants = makeSnippet(
            Math.min(labelIdx, countIdx),
            Math.max(labelIdx, countIdx),
          );
        }
      };

      // Pass 1: strong directional bindings (suffix binds left, prefix binds right)
      for (let i = 0; i < tokens.length; i += 1) {
        if (used.has(i)) continue;
        const tok = tokens[i];
        if (tok.kind === 'suffix' && i > 0 && !used.has(i - 1)) {
          if (tokens[i - 1].kind === 'count' && isAdjacent(tokens[i - 1], tok)) {
            record(i, i - 1);
          }
        } else if (tok.kind === 'prefix' && i + 1 < tokens.length && !used.has(i + 1)) {
          if (tokens[i + 1].kind === 'count' && isAdjacent(tok, tokens[i + 1])) {
            record(i, i + 1);
          }
        }
      }

      // Pass 2: iteratively bind unambiguous neutral label <-> count pairs
      let changed = true;
      while (changed) {
        changed = false;
        for (let i = 0; i < tokens.length; i += 1) {
          if (used.has(i) || tokens[i].kind !== 'count') continue;
          const leftOk =
            i > 0 &&
            !used.has(i - 1) &&
            tokens[i - 1].kind === 'neutral' &&
            isAdjacent(tokens[i - 1], tokens[i]);
          const rightOk =
            i + 1 < tokens.length &&
            !used.has(i + 1) &&
            tokens[i + 1].kind === 'neutral' &&
            isAdjacent(tokens[i], tokens[i + 1]);
          if (leftOk && !rightOk) {
            record(i - 1, i);
            changed = true;
          } else if (rightOk && !leftOk) {
            record(i + 1, i);
            changed = true;
          }
        }
      }

      return result;
    };

    const extractMetricsFromLine = (line) => {
      const tokens = [];
      LINE_TOKEN_RE.lastIndex = 0;
      let m;
      while ((m = LINE_TOKEN_RE.exec(line)) !== null) {
        const start = m.index;
        const end = start + m[0].length;
        if (m[1]) continue; // price token
        if (m[2]) {
          tokens.push({ kind: 'suffix', metric: 'views', start, end, raw: m[0] });
        } else if (m[3]) {
          tokens.push({ kind: 'suffix', metric: 'wants', start, end, raw: m[0] });
        } else if (m[4]) {
          tokens.push({ kind: 'suffix', metric: 'other', start, end, raw: m[0] });
        } else if (m[5]) {
          const kind = /[:：]$/.test(m[0]) ? 'prefix' : 'neutral';
          tokens.push({ kind, metric: 'views', start, end, raw: m[0] });
        } else if (m[6]) {
          const kind = /[:：]$/.test(m[0]) ? 'prefix' : 'neutral';
          tokens.push({ kind, metric: 'wants', start, end, raw: m[0] });
        } else if (m[7]) {
          const kind = /[:：]$/.test(m[0]) ? 'prefix' : 'neutral';
          tokens.push({ kind, metric: 'other', start, end, raw: m[0] });
        } else if (m[8]) {
          const prevChar = start > 0 ? line[start - 1] : '';
          const nextChar = end < line.length ? line[end] : '';
          if (prevChar && INVALID_COUNT_PREV_RE.test(prevChar)) continue;
          if (nextChar && INVALID_COUNT_NEXT_RE.test(nextChar)) continue;
          const value = parseCount(m[8]);
          if (value !== null) {
            tokens.push({ kind: 'count', value, start, end, raw: m[0] });
          }
        }
      }

      return pairMetricTokens(
        tokens,
        (a, b) => /^[ \t]*$/.test(line.slice(a.end, b.start)),
        (lo, hi) => line.slice(tokens[lo].start, tokens[hi].end).trim(),
      );
    };

    const classifySiblingText = (text) => {
      if (!text || text.length > 24 || /[¥￥]/.test(text)) return null;
      if (PURE_COUNT_RE.test(text)) {
        const value = parseCount(text);
        return value === null ? null : { kind: 'count', value, raw: text };
      }
      if (/^(?:次|人)浏览量?(?:了)?$/.test(text)) {
        return { kind: 'suffix', metric: 'views', raw: text };
      }
      if (/^人想要(?:了)?$/.test(text)) {
        return { kind: 'suffix', metric: 'wants', raw: text };
      }
      if (/^(?:人收藏|人超赞|人点赞|条留言|条评论|次曝光)$/.test(text)) {
        return { kind: 'suffix', metric: 'other', raw: text };
      }
      if (/^(?:浏览量|浏览人数|浏览数|浏览)[ \t]*[:：]?$/.test(text)) {
        return { kind: /[:：]$/.test(text) ? 'prefix' : 'neutral', metric: 'views', raw: text };
      }
      if (/^(?:想要人数|想要数|想要(?:了)?)[ \t]*[:：]?$/.test(text)) {
        return { kind: /[:：]$/.test(text) ? 'prefix' : 'neutral', metric: 'wants', raw: text };
      }
      if (/^(?:收藏数?|超赞数?|点赞数?|留言数?|评论数?|曝光数?|咨询数?)[ \t]*[:：]?$/.test(text)) {
        return { kind: /[:：]$/.test(text) ? 'prefix' : 'neutral', metric: 'other', raw: text };
      }
      return null;
    };

    const extractMetrics = (root) => {
      let views = null;
      let wants = null;
      let evidenceViews = null;
      let evidenceWants = null;

      const absorb = (found) => {
        if (views === null && found.views !== null) {
          views = found.views;
          evidenceViews = found.evidenceViews;
        }
        if (wants === null && found.wants !== null) {
          wants = found.wants;
          evidenceWants = found.evidenceWants;
        }
      };

      const lines = collectTextLines(root);
      for (const line of lines) {
        absorb(extractMetricsFromLine(line));
        if (views !== null && wants !== null) break;
      }

      if (views === null || wants === null) {
        const walkSiblings = (node, isRoot) => {
          if (!node || isIgnoredNode(node)) return;
          if (!isRoot && isExcludedContainer(node)) return;
          const children = node.children ? Array.from(node.children) : [];
          if (children.length >= 2) {
            const tokens = [];
            children.forEach((child, idx) => {
              if (isIgnoredNode(child) || isExcludedContainer(child)) return;
              const tok = classifySiblingText(getDirectText(child));
              if (tok) tokens.push({ ...tok, domIndex: idx });
            });
            if (tokens.length >= 2) {
              const found = pairMetricTokens(
                tokens,
                (a, b) => b.domIndex === a.domIndex + 1,
                (lo, hi) => `${tokens[lo].raw} ${tokens[hi].raw}`,
              );
              absorb(found);
            }
          }
          if (views !== null && wants !== null) return;
          for (const child of children) {
            walkSiblings(child, false);
            if (views !== null && wants !== null) return;
          }
        };
        walkSiblings(root, true);
      }

      return {
        views,
        wants,
        evidenceViews,
        evidenceWants,
      };
    };

    const extractPrice = (root, market = false) => {
      if (market) {
        const visible = (node) => {
          if (isIgnoredNode(node) || isExcludedContainer(node) || isNonPrimaryPriceNode(node)) return null;
          if (PRICE_ELEMENT_RE.test(getMeta(node))) {
            const text = collectTextLines(node, { skipNonPrimaryPrice: true }).join('').normalize('NFKC');
            const amount = text.match(/^\s*[¥￥]?\s*(\d[\d,]*(?:\s*\.\s*\d{1,2})?)\s*(?:元|起)?\s*$/);
            if (amount) {
              const price = Number(amount[1].replace(/[,\s]/g, ''));
              if (Number.isFinite(price)) return { price, evidencePrice: text };
            }
          }
          for (const child of node.children || []) {
            const found = visible(child);
            if (found) return found;
          }
          return null;
        };
        const labelled = visible(root);
        if (labelled) return labelled;
      }
      const lines = collectTextLines(root, { skipNonPrimaryPrice: true });
      const priceRe = /[¥￥][ \t]*([\d,]+(?:\.\d{1,2})?)/g;
      for (const line of lines) {
        if (market && !/^[¥￥]\s*\d[\d,.\s]*\s*(?:元|起)?$/.test(line)) continue;
        priceRe.lastIndex = 0;
        let m;
        while ((m = priceRe.exec(line)) !== null) {
          const before = line.slice(Math.max(0, m.index - 16), m.index);
          if (NON_PRIMARY_PRICE_PREFIX_RE.test(before)) continue;
          const value = Number(m[1].replace(/,/g, ''));
          if (Number.isFinite(value)) {
            return {
              price: value,
              evidencePrice: m[0].replace(/[ \t]+/g, ''),
            };
          }
        }
      }
      return { price: null, evidencePrice: null };
    };

    const cleanDocTitle = (rawTitle) => {
      const trimmed = String(rawTitle || '').trim();
      const stripped = trimmed
        .replace(/[\s_-]*(?:[|｜·-]\s*)?(?:闲鱼(?:网页版)?|goofish)$/i, '')
        .replace(/[\s_-]+$/, '')
        .trim();
      return stripped || trimmed;
    };

    const isValidTitleCandidate = (text) => {
      if (!text || text.length < 2) return false;
      if (LOGO_TITLE_RE.test(text)) return false;
      if (/^[¥￥\d,.\s+]+$/.test(text)) return false;
      if (/^(?:在售|已下架|已卖出|已售出|审核中|发布中)$/.test(text)) return false;
      return true;
    };

    const extractDetailTitle = (container) => {
      const h1s = [];
      const titleEls = [];
      const descEls = [];
      const h2s = [];

      const walk = (node, isRoot) => {
        if (!node || isIgnoredNode(node)) return;
        if (!isRoot && isExcludedContainer(node)) return;
        const tag = String(node.tagName || '').toUpperCase();
        if (tag === 'HEADER' || tag === 'NAV' || tag === 'FOOTER') return;
        const meta = getMeta(node);
        const text = getDirectText(node);
        const isCleanTitle =
          isValidTitleCandidate(text) &&
          text.length <= 200 &&
          !/[¥￥][ \t]*\d/.test(text) &&
          !/\r?\n/.test(text);
        if (tag === 'H1' && isCleanTitle) {
          h1s.push(text);
        } else if (
          /(?:title|subject|name)/i.test(meta) &&
          !TITLE_EXCLUDE_ATTR_RE.test(meta) &&
          isCleanTitle
        ) {
          titleEls.push(text);
        } else if (
          /desc/i.test(meta) &&
          !TITLE_EXCLUDE_ATTR_RE.test(meta) &&
          isCleanTitle
        ) {
          descEls.push(text);
        } else if (tag === 'H2' && isCleanTitle) {
          h2s.push(text);
        }
        const children = node.children ? Array.from(node.children) : [];
        for (const child of children) {
          walk(child, false);
        }
      };

      walk(container, true);
      if (h1s.length > 0) return h1s[0];
      if (titleEls.length > 0) return titleEls[0];
      if (h2s.length > 0) return h2s[0];
      if (descEls.length > 0) return descEls[0];
      return cleanDocTitle(document?.title);
    };

    const findMainContainer = (body) => {
      if (!body || !body.children || body.children.length === 0) {
        return { container: body, scope: 'fallback' };
      }
      const candidates = [];
      const walk = (node, depth) => {
        if (!node || isIgnoredNode(node) || isExcludedContainer(node)) return;
        const tag = String(node.tagName || '').toUpperCase();
        if (tag === 'HEADER' || tag === 'NAV' || tag === 'FOOTER') return;
        const isMain =
          tag === 'MAIN' ||
          getAttr(node, 'role') === 'main' ||
          MAIN_CONTAINER_ATTR_RE.test(getMeta(node));
        if (isMain && getDirectText(node)) {
          candidates.push({ node, depth });
        }
        const children = node.children ? Array.from(node.children) : [];
        for (const child of children) {
          walk(child, depth + 1);
        }
      };

      for (const child of Array.from(body.children)) {
        walk(child, 1);
      }

      if (candidates.length === 0) {
        return { container: body, scope: 'fallback' };
      }

      // Prefer deepest candidate that contains meaningful product signals
      candidates.sort((a, b) => b.depth - a.depth);
      for (const { node } of candidates) {
        const hasPrice = extractPrice(node).price !== null;
        const m = extractMetrics(node);
        if (hasPrice || m.views !== null || m.wants !== null) {
          return { container: node, scope: 'main' };
        }
      }
      return { container: candidates[0].node, scope: 'main' };
    };

    const extractStatusHint = (card, title = '') => {
      const matchStatusExact = (text) => {
        if (/^(?:已卖出|已售出|交易成功|已成交)$/.test(text)) return '已卖出';
        if (/^(?:已下架|已关闭|已失效)$/.test(text)) return '已下架';
        if (/^(?:审核中|发布中|待审核)$/.test(text)) return '审核中';
        if (/^(?:在售|出售中|售卖中|展示中)$/.test(text)) return '在售';
        return null;
      };
      const matchStatusBounded = (text) => {
        if (/(?:^|[\s·|｜,/])(?:已卖出|已售出|交易成功|已成交)(?:$|[\s·|｜,/])/.test(text)) return '已卖出';
        if (/(?:^|[\s·|｜,/])(?:已下架|已关闭|已失效)(?:$|[\s·|｜,/])/.test(text)) return '已下架';
        if (/(?:^|[\s·|｜,/])(?:审核中|发布中|待审核)(?:$|[\s·|｜,/])/.test(text)) return '审核中';
        if (/(?:^|[\s·|｜,/])(?:在售|出售中|售卖中|展示中)(?:$|[\s·|｜,/])/.test(text)) return '在售';
        return null;
      };

      let badgeStatus = null;
      const walkBadges = (node, isRoot) => {
        if (badgeStatus || !node || isIgnoredNode(node)) return;
        if (!isRoot && isExcludedContainer(node)) return;
        const text = getDirectText(node);
        const children = node.children ? Array.from(node.children) : [];
        if (children.length === 0 && text.length <= 10) {
          const exact = matchStatusExact(text);
          if (exact) {
            badgeStatus = exact;
            return;
          }
        }
        for (const child of children) {
          walkBadges(child, false);
          if (badgeStatus) return;
        }
      };
      walkBadges(card, true);
      if (badgeStatus) return badgeStatus;

      const lines = collectTextLines(card);
      for (const line of lines) {
        if (title && line === title) continue;
        const found = matchStatusBounded(line);
        if (found) return found;
      }
      return null;
    };

    const extractCardTitle = (card, itemId, pageOrigin) => {
      const titleCandidates = [];
      const linkCandidates = [];

      const walk = (node, isRoot) => {
        if (!node || isIgnoredNode(node)) return;
        if (!isRoot && isExcludedContainer(node)) return;
        const tag = String(node.tagName || '').toUpperCase();
        const meta = getMeta(node);
        const text = getDirectText(node);
        if (
          (HEADING_TAGS.has(tag) || (TITLE_ATTR_RE.test(meta) && !TITLE_EXCLUDE_ATTR_RE.test(meta))) &&
          isValidTitleCandidate(text)
        ) {
          titleCandidates.push(text);
        }
        const href = getAttr(node, 'href');
        if (href) {
          const parsed = extractItemIdFromUrl(href, pageOrigin);
          if (parsed && parsed.item_id === itemId && isValidTitleCandidate(text) && !/^img$/i.test(text)) {
            const label = getAttr(node, 'title') || getAttr(node, 'aria-label');
            if (isValidTitleCandidate(label)) linkCandidates.push(label);
            else if (!/[¥￥]/.test(text) && !/[\r\n]/.test(text)) linkCandidates.push(text);
          }
        }
        const children = node.children ? Array.from(node.children) : [];
        for (const child of children) {
          walk(child, false);
        }
      };

      walk(card, true);
      if (titleCandidates.length > 0) return titleCandidates[0];
      if (linkCandidates.length > 0) return linkCandidates[0];

      const lines = collectTextLines(card);
      for (const line of lines) {
        if (
          isValidTitleCandidate(line) &&
          !/^img$/i.test(line) &&
          extractMetricsFromLine(line).views === null &&
          extractMetricsFromLine(line).wants === null
        ) {
          return line;
        }
      }
      return '';
    };

    const extractListPage = (pageUrl, pageType, sellerId = null) => {
      const body = document?.body;
      const market = pageType !== 'my_listings';
      const empty = {
        ok: false,
        code: 'empty_list',
        error: market ? '当前页面没有可识别的公开商品卡片。' : '当前列表页未识别到在售商品卡片，请切换到“我的发布/宝贝”标签后重试。',
      };
      if (!body) return empty;

      const seeds = [];
      const walkSeeds = (node, isRoot) => {
        if (!node || isIgnoredNode(node)) return;
        if (!isRoot && isExcludedContainer(node)) return;
        if (market && ['HEADER', 'NAV', 'FOOTER', 'ASIDE'].includes(node.tagName)) return;

        let itemId = null;
        let itemUrl = null;
        const href = getAttr(node, 'href');
        if (href) {
          const parsed = extractItemIdFromUrl(href, pageUrl.href);
          if (parsed) {
            itemId = parsed.item_id;
            itemUrl = parsed.url;
          }
        }
        if (!itemId) {
          const dataId = getAttr(node, 'data-item-id');
          const normalized = normalizeItemId(dataId);
          if (normalized) {
            itemId = normalized;
            itemUrl = `${pageUrl.origin}/item?id=${normalized}`;
          }
        }
        if (itemId) {
          seeds.push({ node, itemId, itemUrl });
        }

        const children = node.children ? Array.from(node.children) : [];
        for (const child of children) {
          walkSeeds(child, false);
        }
      };

      walkSeeds(body, true);

      const distinctIdsCache = new Map();
      const getDistinctItemIds = (node) => {
        if (distinctIdsCache.has(node)) return distinctIdsCache.get(node);
        const ids = new Set();
        const collect = (n) => {
          if (!n || isIgnoredNode(n) || isExcludedContainer(n)) return;
          const href = getAttr(n, 'href');
          if (href) {
            const parsed = extractItemIdFromUrl(href, pageUrl.href);
            if (parsed) ids.add(parsed.item_id);
          }
          const dataId = normalizeItemId(getAttr(n, 'data-item-id'));
          if (dataId) ids.add(dataId);
          const children = n.children ? Array.from(n.children) : [];
          for (const child of children) collect(child);
        };
        collect(node);
        distinctIdsCache.set(node, ids);
        return ids;
      };

      const resolveCardRoot = (seedNode, itemId) => {
        let card = seedNode;
        while (card.parentElement) {
          const parent = card.parentElement;
          const pTag = String(parent.tagName || '').toUpperCase();
          if (pTag === 'BODY' || pTag === 'HTML' || pTag === 'MAIN' || pTag === 'UL' || pTag === 'OL') {
            break;
          }
          if (isExcludedContainer(parent)) break;
          const ids = getDistinctItemIds(parent);
          if (ids.size !== 1 || !ids.has(itemId)) break;
          const cardIsSelfContained =
            CARD_ITEM_ATTR_RE.test(getMeta(card)) ||
            extractPrice(card, market).price !== null;
          const parentIsList = CARD_LIST_ATTR_RE.test(getMeta(parent)) &&
            (!market || !CARD_ITEM_ATTR_RE.test(getMeta(parent)));
          if (cardIsSelfContained && parentIsList) {
            break;
          }
          card = parent;
        }
        return card;
      };

      const seenIds = new Set();
      const items = [];

      for (const seed of seeds) {
        if (market && items.length >= 120) break;
        if (seenIds.has(seed.itemId)) continue;

        const card = resolveCardRoot(seed.node, seed.itemId);
        const title = extractCardTitle(card, seed.itemId, pageUrl.href);
        const { price, evidencePrice } = extractPrice(card, market);
        const { views, wants, evidenceViews, evidenceWants } = extractMetrics(card);
        const statusHint = extractStatusHint(card, title);
        const cardSeller = market ? extractSellerId(card, pageUrl.href) : null;
        if (market && (!title || (sellerId && cardSeller && sellerId !== cardSeller))) continue;

        seenIds.add(seed.itemId);
        items.push({
          item_id: seed.itemId,
          url: seed.itemUrl,
          title,
          price,
          views,
          wants,
          status_hint: statusHint,
          ...(market ? { seller_id: cardSeller || sellerId } : {}),
          evidence: {
            views: evidenceViews,
            wants: evidenceWants,
            price: evidencePrice,
          },
        });
      }

      if (items.length === 0) return empty;

      return {
        ok: true,
        page_type: pageType,
        url: pageUrl.href,
        items,
      };
    };

    const pageUrl = new URL(location.href);
    if (pageUrl.protocol !== 'http:' && pageUrl.protocol !== 'https:') {
      return {
        ok: false,
        code: 'unsupported_page',
        error: '请先打开闲鱼商品详情页，或“我的发布”商品列表页。',
      };
    }

    const host = pageUrl.hostname.toLowerCase();
    const path = (pageUrl.pathname.replace(/\/+$/, '') || '/').toLowerCase();
    if (LIST_HOSTS.has(host)) {
      const gateText = getDirectText(document.body);
      if (gateText.length < 360 && /(?:非法访问|安全验证|访问受限|请先登录|请登录后)/.test(gateText)) {
        return { ok: false, code: 'access_gate', error: '闲鱼访问受限或要求登录，请在浏览器中处理后再采集。' };
      }
    }

    if (DETAIL_HOSTS.has(host) && DETAIL_PATHS.has(path)) {
      const parsed = extractItemIdFromUrl(pageUrl.href, pageUrl.href);
      if (!parsed) {
        return {
          ok: false,
          code: 'invalid_item_id',
          error: '当前链接未包含可识别的闲鱼商品编号。',
        };
      }

      const { container, scope } = findMainContainer(document?.body);
      const title = extractDetailTitle(container);
      const { price, evidencePrice } = extractPrice(container, true);
      const { views, wants, evidenceViews, evidenceWants } = extractMetrics(container);

      return {
        ok: true,
        page_type: 'detail',
        url: pageUrl.href,
        item: {
          item_id: parsed.item_id,
          url: pageUrl.href,
          title,
          price,
          views,
          wants,
          seller_id: extractSellerId(container, pageUrl.href),
          evidence: {
            views: evidenceViews,
            wants: evidenceWants,
            price: evidencePrice,
            scope,
          },
        },
      };
    }

    const isListPath = LIST_PATH_PREFIXES.some(
      (prefix) => path === prefix || path.startsWith(`${prefix}/`),
    );
    if (LIST_HOSTS.has(host) && isListPath) {
      const sellerId = sellerIdFromUrl(pageUrl.href, pageUrl.href);
      if (sellerId) return extractListPage(pageUrl, 'seller_listings', sellerId);
      return extractListPage(pageUrl, 'my_listings');
    }
    if (LIST_HOSTS.has(host) && path === '/search' && pageUrl.searchParams.get('q')?.trim()) {
      return extractListPage(pageUrl, 'search_results');
    }

    return {
      ok: false,
      code: 'unsupported_page',
      error: '请先打开闲鱼商品详情页，或“我的发布”商品列表页。',
    };
  } catch (error) {
    return {
      ok: false,
      code: 'extract_error',
      error: error instanceof Error ? error.message : String(error),
    };
  }
}

export function extractVisibleListing() {
  const result = extractVisiblePage();
  if (!result.ok) {
    throw new Error(result.error);
  }
  if (result.page_type !== 'detail') {
    throw new Error('请先打开闲鱼商品详情页。');
  }
  return result.item;
}

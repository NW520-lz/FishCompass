// Runs in the page's isolated world through chrome.scripting.
export function advanceMarketList(lastItemId, allowNext) {
  const displayed = (element) => {
    if (!element.getClientRects().length || element.closest('[hidden],[aria-hidden="true"]')) return false;
    const style = getComputedStyle(element);
    return style.visibility === 'visible' && style.display !== 'none';
  };
  const controls = [...document.querySelectorAll('button, a, [role="button"]')];
  const enabled = (control) => displayed(control) && !control.disabled &&
    !control.closest('[aria-disabled="true"], [disabled], header, aside, footer') &&
    !/disabled/i.test(String(control.className)) && (!control.target || control.target === '_self') &&
    (!control.href || new URL(control.href, location.href).origin === location.origin);
  const label = (control) => [
    control.getAttribute('aria-label'), control.getAttribute('title'), control.innerText,
  ].filter(Boolean).map((text) => text.trim());
  const more = controls.find((control) =>
    enabled(control) && label(control).some((text) => /^(?:点击)?加载更多(?:商品)?$/.test(text)));
  if (more) {
    more.click();
    return 'more';
  }

  const card = [...document.querySelectorAll('a[href]')].find((link) => {
    if (!link.href.includes(lastItemId)) return false;
    const url = new URL(link.href, location.href);
    return (/^\/item(?:\.htm)?\/?$/.test(url.pathname) &&
      (url.searchParams.get('id') || url.searchParams.get('itemId')) === lastItemId);
  });
  let scroller = document.scrollingElement;
  for (let node = card?.parentElement; node && node !== document.body; node = node.parentElement) {
    if (/^(auto|scroll|overlay)$/.test(getComputedStyle(node).overflowY) && node.scrollHeight > node.clientHeight + 4) {
      scroller = node;
      break;
    }
  }
  if (scroller && scroller.scrollTop + scroller.clientHeight + 4 < scroller.scrollHeight) {
    scroller.scrollTop += Math.max(200, Math.floor(scroller.clientHeight * 0.85));
    return 'scroll';
  }

  if (allowNext) {
    const next = controls.find((control) => enabled(control) && (
      label(control).some((text) => /^(?:下一页\s*[>›»→]?|next(?: page)?)$/i.test(text)) ||
      control.getAttribute('rel') === 'next'
    ));
    if (next) {
      next.click();
      return 'next';
    }
  }
  return 'bottom';
}

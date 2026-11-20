// 工单03的独立只读原型。纯函数同时由扩展与离线测试使用，不访问网络。
(function (root) {
  const privateParam = /token|cookie|session|auth|password|secret|signature|(?:^|_)sid$|nick|address/i;
  function identifyShop(input) {
    let url;
    try { url = new URL(input); } catch (_) { throw new Error('invalid_shop_url'); }
    const match = url.hostname.match(/^shop(\d+)\.(?:taobao|tmall)\.com$/);
    const named = /^[a-z0-9-]+\.tmall\.com$/.test(url.hostname) &&
      !/^(?:www|detail|login|passport|cart|buy|member|list|chaoshi)\./.test(url.hostname);
    if (url.protocol !== 'https:' || url.username || url.password || url.port ||
        (!match && !named) || !/^\/(?:index\.htm|search\.htm|view_shop\.htm)?$/.test(url.pathname) ||
        [...url.searchParams.keys()].some(k => privateParam.test(k)) || url.hash) throw new Error('invalid_shop_url');
    return {url: url.href, shopId: match ? match[1] : null, host: url.hostname, needsPageIdentity: !match};
  }
  // 两家店的搜索表单按GBK提交。用浏览器自带的解码表反建字符映射。
  let gbk;
  function encodeKeyword(word) {
    if (!gbk && /[^\x00-\x7f]/.test(word)) {
      gbk = new Map([['€', [0x80]]]);
      const decoder = new TextDecoder('gbk');
      for (let a = 0x81; a <= 0xfe; a++) for (let b = 0x40; b <= 0xfe; b++) {
        if (b === 0x7f) continue;
        const char = decoder.decode(Uint8Array.of(a, b));
        if (Array.from(char).length === 1 && char !== '�' && !gbk.has(char)) gbk.set(char, [a, b]);
      }
    }
    return Array.from(word, ch => {
      if (ch.codePointAt(0) < 128) return encodeURIComponent(ch);
      const bytes = gbk.get(ch);
      return bytes ? bytes.map(n => '%' + n.toString(16).toUpperCase()).join('') : encodeURIComponent('&#' + ch.codePointAt(0) + ';');
    }).join('');
  }
  function salesUrl(input, keyword = '') {
    const shop = identifyShop(input);
    const word = keyword.trim();
    const base = new URL(word ? '/view_shop.htm' : '/search.htm', shop.url);
    base.search = word ? '?search=y&orderType=hotsell_desc&keyword=' + encodeKeyword(word) : '?orderType=hotsell_desc';
    return base.href;
  }
  // URLSearchParams按UTF-8解码；两段GBK关键词要在解码前比较。
  function requestedWord(url) {
    return (url.search.match(/(?:^\?|&)keyword=([^&]*)/)?.[1] || '')
      .replace(/\+/g, '%20').replace(/%[\da-f]{2}/gi, b => b.toUpperCase());
  }
  function isListResponse(input, pageUrl) {
    try {
      const page = new URL(pageUrl);
      const req = new URL(input, page);
      return req.origin === page.origin && req.pathname === '/i/asynSearch.htm' &&
        req.searchParams.get('orderType') === 'hotsell_desc' && page.searchParams.get('orderType') === 'hotsell_desc' &&
        (req.searchParams.get('pageNo') || '1') === '1' && requestedWord(req) === requestedWord(page) && (page.searchParams.get('pageNo') || '1') === '1';
    } catch (_) { return false; }
  }
  function decodeListBody(body, callback) {
    if (typeof body !== 'string' || !/^jsonp\d+$/.test(callback || '')) return null;
    const match = /^\s*(jsonp\d+)\s*\(([\s\S]*)\)\s*;?\s*$/.exec(body);
    if (!match || match[1] !== callback) return null;
    try {
      const fragment = JSON.parse(match[2]);
      return typeof fragment === 'string' ? fragment : null;
    } catch (_) { return null; }
  }
  function readRanking(snapshot, limit = 10) {
    const stop = status => ({status, items: []});
    if (!Number.isInteger(limit) || limit < 1 || limit > 10) return stop('invalid_limit');
    if (['login_required', 'verification_required'].includes(snapshot.gate)) return stop(snapshot.gate);
    const identity = identifyShop(snapshot.pageUrl);
    if (identity.shopId && snapshot.shop?.shopId && identity.shopId !== String(snapshot.shop.shopId))
      return stop('shop_identity_mismatch');
    if (!/^(?:销量|总销量|月销量)$/.test(snapshot.sort?.text || '') ||
        snapshot.sort?.selected !== true || snapshot.sort?.direction !== 'desc') return stop('sales_sort_unconfirmed');
    const items = [];
    let rank = 0, rejectedCount = 0;
    const number = value => /^\d+$/.test(String(value || '')) ? String(value) : null;
    const str = value => typeof value === 'string' ? value.trim().slice(0, 500) : '';
    for (const c of snapshot.cards || []) {
      if (c.placement !== 'listing') continue;
      if (++rank > limit) break;
      const itemId = number(c.itemId);
      const sourceUrl = publicUrl(c.sourceUrl, ['detail.tmall.com', 'item.taobao.com']);
      const title = str(c.title);
      if (!itemId || !sourceUrl || new URL(sourceUrl).searchParams.get('id') !== itemId || !title) {
        rejectedCount++; continue;
      }
      items.push({rank, itemId, title, sourceUrl, priceText: str(c.priceText), salesText: str(c.salesText),
        imageUrl: publicUrl(c.imageUrl, ['alicdn.com'], true)});
    }
    return {status: items.length === limit ? 'ok' : 'partial',
      shop: {shopId: number(snapshot.shop?.shopId) || identity.shopId, sellerId: number(snapshot.shop?.sellerId), name: str(snapshot.shop?.name)},
      sort: {text: str(snapshot.sort.text), period: 'unknown', periodText: str(snapshot.sort.periodText)},
      pageUrl: identity.url, items, rejectedCount};
  }
  // 返回完整公共链接；发现账号类参数时拒绝整个链接，不截掉活动入口参数冒充原链接。
  function publicUrl(value, hosts, subdomains = false) {
    try {
      const u = new URL(value);
      if (!['https:', 'http:'].includes(u.protocol) || u.username || u.password || u.port || u.hash ||
          !hosts.some(h => u.hostname === h || (subdomains && u.hostname.endsWith('.' + h))) ||
          [...u.searchParams.keys()].some(k => privateParam.test(k))) return null;
      return u.href;
    } catch (_) { return null; }
  }
  function trialAccess(now, state, slots = [[0, 30], [12, 0], [20, 30]]) {
    const minute = ((now / 60000 + 8 * 60) % 1440 + 1440) % 1440;
    if (slots.some(([h, m]) => { const delta = Math.abs(minute - (h * 60 + m)); return Math.min(delta, 1440 - delta) <= 30; }))
      return {status: 'scheduled_window'};
    if (state.running) return {status: 'collection_running'};
    if (Number.isFinite(state.lastOpen) && now - state.lastOpen < 8000) return {status: 'page_interval'};
    return {status: 'allowed'};
  }
  async function runTrial(input, browser, slots) {
    const target = identifyShop(input);
    const startedAt = browser.now();
    const access = trialAccess(startedAt, await browser.state(), slots);
    const finish = async result => {
      const event = {...result, at: browser.now(), startedAt};
      await browser.record(event);
      return event;
    };
    if (access.status !== 'allowed') return finish({...access, openedPages: 0, items: []});
    await browser.record({status: 'planned', at: startedAt, plannedPages: 1});
    let tab;
    try { tab = await browser.open(target.url); }
    catch (_) { return finish({status: 'open_failed', openedPages: 1, items: []}); }
    let lastResult = {status: 'data_not_found', items: []};
    while (browser.now() - startedAt < 30000) {
      const current = trialAccess(browser.now(), await browser.state(), slots);
      if (['collection_running', 'scheduled_window'].includes(current.status))
        return finish({status: current.status, openedPages: 1, items: []});
      let page;
      try { page = await browser.read(tab); }
      catch (_) { return finish({status: 'read_failed', openedPages: 1, items: []}); }
      if (page.status === 'login_required' || page.status === 'verification_required')
        return finish({status: page.status, openedPages: 1, items: []});
      if (page.status === 'ready') {
        try {
          if (!/^\d+$/.test(String(page.responseShopId || '')))
            return finish({status: 'shop_identity_unconfirmed', openedPages: 1, items: []});
          if (target.shopId && String(page.responseShopId) !== target.shopId)
            return finish({status: 'shop_identity_mismatch', openedPages: 1, items: []});
          if (requestedWord(new URL(page.snapshot.pageUrl)) !== requestedWord(new URL(target.url)))
            return finish({status: 'keyword_mismatch', openedPages: 1, items: []});
          lastResult = readRanking(page.snapshot);
          if (page.complete && lastResult.status === 'partial' && !lastResult.rejectedCount)
            lastResult.status = lastResult.items.length ? 'short_list' : 'empty_list';
          if (page.complete || lastResult.status === 'ok') return finish({...lastResult, openedPages: 1});
        }
        catch (_) { return finish({status: 'read_failed', openedPages: 1, items: []}); }
      }
      if (page.status === 'unsupported_layout') return finish({status: page.status, openedPages: 1, items: []});
      const beforeWait = browser.now();
      await browser.sleep(500);
      if (browser.now() - beforeWait > 2500) return finish({status: 'interrupted', openedPages: 1, items: []});
    }
    return finish({...lastResult, openedPages: 1});
  }
  const api = {isListResponse, decodeListBody, salesUrl, identifyShop, readRanking, trialAccess, runTrial};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.TPMShop = api;
})(typeof self !== 'undefined' ? self : globalThis);

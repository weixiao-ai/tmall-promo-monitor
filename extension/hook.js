// document_start：店铺页只观察同源的销量列表，详情页保留原有的getdesc读取。
(() => {
  let keepList;
  const shop = location.hostname === 'detail.tmall.com' ? null : window.TPMShop;
  if (shop) {
    // JSONP回调收到的参数已经是解码后的HTML。template内容始终脱离宿主文档。
    function capture(html) {
      if (typeof html !== 'string') return;
      const template = document.createElement('template');
      template.innerHTML = html;
      const fragment = template.content;
      const idField = name => {
        const el = fragment.querySelector('[name="' + name + '"]');
        const value = el?.getAttribute('value') || html.match(new RegExp('\\b' + name + '["\\x27\\s]*[:=]["\\x27\\s]*(\\d+)\\b', 'i'))?.[1];
        return /^\d+$/.test(value || '') ? value : null;
      };
      const list = fragment.querySelector('.J_TItems');
      const empty = [...fragment.querySelectorAll('strong')].some(el =>
        el.textContent.trim() === '没找到符合条件的商品,换个条件或关键词试试吧。');
      if (!empty && !list?.querySelector('dl.item')) {
        window.__tpmShopList = {status: 'unsupported_layout'};
        return;
      }
      const cards = [...(list?.querySelectorAll('dl.item') || [])].slice(0, 10).map(card => {
        const a = card.querySelector('a.item-name[href]');
        const href = a?.getAttribute('href');
        let link;
        try { if (href) link = new URL(href, location.href); } catch (_) {}
        const img = card.querySelector('dt img');
        const src = img?.getAttribute('data-ks-lazyload') || img?.getAttribute('src') || '';
        const price = card.querySelector('.c-price')?.textContent.trim() || '';
        return {placement: 'listing', itemId: link?.searchParams.get('id'), sourceUrl: link?.href,
          title: a?.textContent.trim(), imageUrl: src.startsWith('//') ? 'https:' + src : src,
          priceText: /^\d+(?:\.\d+)?$/.test(price) ? price : '', salesText: ''};
      });
      const shopId = idField('shop_id');
      window.__tpmShopList = {status: 'ready', responseShopId: shopId, complete: true,
        snapshot: {pageUrl: location.href, shop: {shopId, sellerId: idField('seller_id')},
          sort: {text: '销量', selected: true, direction: 'desc'}, cards}};
    }
    // 脚本标签传输的JSONP不经过fetch/XHR。旁听该请求自己的回调，原参数原样传给页面。
    const watched = new WeakSet();
    const observeScript = script => {
      if (script.tagName !== 'SCRIPT' || !shop.isListResponse(script.src, location.href)) return;
      const callback = new URL(script.src).searchParams.get('callback');
      if (!/^jsonp\d+$/.test(callback || '')) return;
      const original = window[callback];
      if (typeof original !== 'function' || watched.has(original)) return;
      window[callback] = function (...args) {
        window[callback] = original;
        try { capture(args[0]); } catch (_) { window.__tpmShopList = {status: 'unsupported_layout'}; }
        return original.apply(this, args);
      };
      watched.add(window[callback]);
    };
    new MutationObserver(records => {
      for (const record of records) {
        if (record.type === 'attributes') observeScript(record.target);
        else for (const node of record.addedNodes) if (node.nodeType === 1) observeScript(node);
      }
    }).observe(document, {childList: true, subtree: true, attributes: true, attributeFilter: ['src']});
    keepList = (url, body) => {
      if (!shop.isListResponse(url, location.href)) return;
      capture(shop.decodeListBody(body, new URL(url, location.href).searchParams.get('callback')));
    };
  }
  const keep = (url, text) => {
    if (keepList) { keepList(url, text); return; }
    if (String(url).includes('mtop.taobao.detail.getdesc') && typeof text === 'string' && text.length) window.__tpmDesc = text;
  };
  const matches = url => keepList ? shop.isListResponse(url, location.href) :
    String(url).includes('mtop.taobao.detail.getdesc');
  const open = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url) {
    this.__tpmUrl = url;
    return open.apply(this, arguments);
  };
  const send = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function () {
    if (matches(this.__tpmUrl)) this.addEventListener('load', () => {
      try { keep(this.__tpmUrl, this.responseText); } catch (_) {}
    }, {once: true});
    return send.apply(this, arguments);
  };
  const f = window.fetch;
  if (f) window.fetch = function (input) {
    const url = typeof input === 'string' ? input : (input && input.url) || '';
    const response = f.apply(this, arguments);
    if (matches(url)) response.then(r => r.clone().text()).then(text => keep(url, text)).catch(() => {});
    return response;
  };
})();

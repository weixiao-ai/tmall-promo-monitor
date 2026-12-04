// 在页面自己的环境里运行（document_start），只读不改页面的请求和返回内容。
// 商品页：页面请求详情接口getdesc时，把返回的文字留一份，后台从里面取详情图链接。
// 店铺搜索页：销量列表请求 /i/asynSearch.htm 的返回形如 jsonp123("HTML片段")，
// 页面可能用脚本标签取（只能在页面的回调函数被调用时顺手读参数），也可能用XHR或fetch取，两种都接。
(() => {
  const onShop = !['detail.tmall.com', 'item.taobao.com'].includes(location.hostname);
  const shopList = getHtml => {
    try { window.__tpmShopList = {...TPMShop.parseList(getHtml(), document), page: location.href}; }
    catch (e) { window.__tpmShopList = {status: 'unknown_layout'}; }
  };
  const wanted = url => onShop ? TPMShop.isListRequest(String(url), location.href) : String(url).includes('mtop.taobao.detail.getdesc');
  const keep = (url, text) => {
    if (typeof text !== 'string' || !text) return;
    if (onShop) shopList(() => JSON.parse(text.slice(text.indexOf('(') + 1, text.lastIndexOf(')'))));
    else window.__tpmDesc = text;
  };

  if (onShop) {
    const watch = node => {
      if (node.tagName !== 'SCRIPT' || !node.src || !wanted(node.src)) return;
      const name = new URL(node.src).searchParams.get('callback');
      const original = window[name];
      if (typeof original !== 'function') return;
      window[name] = function (html) {
        window[name] = original;
        shopList(() => html);
        return original.apply(this, arguments);
      };
    };
    // 脚本可能先插进页面再设地址，所以地址变化也要看
    new MutationObserver(records => {
      for (const r of records) {
        if (r.type === 'attributes') watch(r.target);
        else r.addedNodes.forEach(n => { if (n.nodeType === 1) [n, ...n.querySelectorAll('script[src]')].forEach(watch); });
      }
    }).observe(document, {childList: true, subtree: true, attributes: true, attributeFilter: ['src']});
  }

  const open = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url) {
    this.__tpmUrl = url;
    return open.apply(this, arguments);
  };
  const send = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function () {
    if (wanted(this.__tpmUrl)) this.addEventListener('load', () => keep(this.__tpmUrl, this.responseText));
    return send.apply(this, arguments);
  };
  const f = window.fetch;
  if (f) window.fetch = function (input) {
    const url = String(input?.url ?? input ?? '');  // 字符串、Request、URL对象都能取到地址
    const response = f.apply(this, arguments);
    if (wanted(url)) response.then(r => r.clone().text()).then(t => keep(url, t)).catch(() => {});
    return response;
  };
})();

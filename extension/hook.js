// 在页面自己的环境里运行（document_start），只读不改页面的请求和返回内容。
// 商品页：页面请求详情接口getdesc时，把返回的文字留一份，后台从里面取详情图链接。
// 店铺搜索页：销量列表由JSONP脚本返回，不经过fetch和XHR，只能在页面的回调函数被调用时顺手读一份参数。
(() => {
  if (location.hostname !== 'detail.tmall.com') {
    const watch = node => {
      if (node.tagName !== 'SCRIPT' || !node.src || !TPMShop.isListRequest(node.src, location.href)) return;
      const name = new URL(node.src).searchParams.get('callback');
      const original = window[name];
      window[name] = function (html) {
        window[name] = original;
        // 解析出错也要把参数原样交给页面，不能让页面的列表因为我们而出不来
        try { window.__tpmShopList = TPMShop.parseList(html, document); }
        catch (e) { window.__tpmShopList = {status: 'unknown_layout'}; }
        return original.apply(this, arguments);
      };
    };
    // 脚本可能先插进页面再设地址，所以地址变化也要看
    new MutationObserver(records => {
      for (const r of records) {
        if (r.type === 'attributes') watch(r.target);
        else r.addedNodes.forEach(watch);
      }
    }).observe(document, {childList: true, subtree: true, attributes: true, attributeFilter: ['src']});
    return;
  }
  const keep = (url, text) => {
    if (String(url).includes('mtop.taobao.detail.getdesc') && typeof text === 'string' && text.length) window.__tpmDesc = text;
  };
  const open = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url) {
    this.__tpmUrl = url;
    return open.apply(this, arguments);
  };
  const send = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function () {
    this.addEventListener('load', () => { try { keep(this.__tpmUrl, this.responseText); } catch (e) {} });
    return send.apply(this, arguments);
  };
  const f = window.fetch;
  if (f) window.fetch = function (input) {
    const url = typeof input === 'string' ? input : (input && input.url) || '';
    return f.apply(this, arguments).then(r => {
      if (String(url).includes('mtop.taobao.detail.getdesc')) r.clone().text().then(t => keep(url, t)).catch(() => {});
      return r;
    });
  };
})();

// 在商品页自己的环境里运行（document_start）：页面请求详情接口getdesc时，把返回的文字留一份，
// 后台从里面取详情图链接。只读，不改请求和返回内容。
(() => {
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

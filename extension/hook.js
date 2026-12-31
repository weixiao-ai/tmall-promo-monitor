// 在页面自己的环境里运行（document_start），只读不改页面的请求和返回内容。
// 商品页：截留详情图接口 getdesc 和动态规格价接口 pcdetail.data.adjust/get（JSONP、XHR、fetch 三种方式都接）。
// 店铺搜索页：销量列表请求 /i/asynSearch.htm 的返回形如 jsonp123("HTML片段")，同样三种方式都接。
(() => {
  const ITEM_HOSTS = ['detail.tmall.com', 'detail.tmall.hk', 'item.taobao.com'];
  const onShop = !ITEM_HOSTS.includes(location.hostname);
  const PRIVATE_KEYS = new Set(['deliveryvo', 'getaddresslist', 'headatmospherebeltvo']);

  const stripPrivate = val => {
    if (!val || typeof val !== 'object') return val;
    if (Array.isArray(val)) return val.map(stripPrivate);
    const out = {};
    for (const [k, v] of Object.entries(val)) {
      if (!PRIVATE_KEYS.has(k.toLowerCase())) out[k] = stripPrivate(v);
    }
    return out;
  };

  const shopList = getHtml => {
    try { window.__tpmShopList = {...TPMShop.parseList(getHtml(), document), page: location.href}; }
    catch (e) { window.__tpmShopList = {status: 'unknown_layout'}; }
  };

  const parseJsonpOrJson = raw => {
    if (raw && typeof raw === 'object') return raw;
    if (typeof raw !== 'string' || !raw) return null;
    try { return JSON.parse(raw); } catch (e) {}
    const l = raw.indexOf('('), r = raw.lastIndexOf(')');
    if (l >= 0 && r > l) {
      try { return JSON.parse(raw.slice(l + 1, r)); } catch (e) {}
    }
    return null;
  };

  const kind = url => {
    const s = String(url || '');
    if (onShop) return TPMShop.isListRequest(s, location.href) ? 'shop' : null;
    if (s.includes('mtop.taobao.detail.getdesc')) return 'desc';
    if (s.includes('mtop.taobao.pcdetail.data.adjust') || s.includes('mtop.taobao.pcdetail.data.get')) return 'adjust';
    return null;
  };

  const keep = (k, raw) => {
    if (!k || raw == null) return;
    if (k === 'shop') {
      if (typeof raw === 'string') shopList(() => JSON.parse(raw.slice(raw.indexOf('(') + 1, raw.lastIndexOf(')'))));
      return;
    }
    if (k === 'desc') {
      const text = typeof raw === 'string' ? raw : JSON.stringify(raw);
      if (text) window.__tpmDesc = text;
      return;
    }
    if (k === 'adjust') {
      const obj = parseJsonpOrJson(raw);
      const data = obj?.data || obj;
      if (!data || typeof data !== 'object') return;
      const sku2info = data.skuCore?.sku2info;
      if (sku2info && typeof sku2info === 'object') {
        window.__tpmAdjust = {
          page: location.href,
          itemId: String(data.item?.itemId || ''),
          sku2info: stripPrivate(sku2info),
        };
      }
    }
  };

  // 商品页的 mtop 接口和店铺页的 asynSearch.htm 都常走 JSONP <script>，必须统一监听
  const watchScript = node => {
    if (node.tagName !== 'SCRIPT' || !node.src) return;
    const k = kind(node.src);
    if (!k) return;
    let name;
    try { name = new URL(node.src, location.href).searchParams.get('callback'); } catch (e) { return; }
    if (!name) return;
    const original = window[name];
    if (typeof original !== 'function' || original.__tpmWrapped) return;
    const wrapped = function (arg) {
      window[name] = original;
      try {
        if (k === 'shop') shopList(() => arg);
        else keep(k, arg);
      } catch (e) {}
      return original.apply(this, arguments);
    };
    wrapped.__tpmWrapped = true;
    window[name] = wrapped;
  };

  new MutationObserver(records => {
    for (const r of records) {
      if (r.type === 'attributes') watchScript(r.target);
      else r.addedNodes.forEach(n => {
        if (n.nodeType === 1) [n, ...n.querySelectorAll('script[src]')].forEach(watchScript);
      });
    }
  }).observe(document, {childList: true, subtree: true, attributes: true, attributeFilter: ['src']});

  const open = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url) {
    this.__tpmKind = kind(url);
    return open.apply(this, arguments);
  };
  const send = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send = function () {
    if (this.__tpmKind) this.addEventListener('load', () => keep(this.__tpmKind, this.responseText));
    return send.apply(this, arguments);
  };
  const f = window.fetch;
  if (f) window.fetch = function (input) {
    const url = String(input?.url ?? input ?? '');
    const k = kind(url);
    const response = f.apply(this, arguments);
    if (k) response.then(r => r.clone().text()).then(t => keep(k, t)).catch(() => {});
    return response;
  };
})();

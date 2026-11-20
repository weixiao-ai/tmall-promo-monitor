// 店铺销量榜：拼销量页地址、认列表请求、解析列表返回。扩展后台、店铺页里的hook.js和离线测试共用。
(function (root) {
  // 店铺搜索按GBK提交搜索词，浏览器没有GBK编码器，用自带的GBK解码反建一张表
  let gbk;
  function encodeKeyword(word) {
    if (!gbk) {
      gbk = new Map();
      const decoder = new TextDecoder('gbk');
      for (let a = 0x81; a <= 0xfe; a++) for (let b = 0x40; b <= 0xfe; b++)
        if (b !== 0x7f) gbk.set(decoder.decode(Uint8Array.of(a, b)), [a, b]);
    }
    return Array.from(word, ch => gbk.has(ch)
      ? gbk.get(ch).map(n => '%' + n.toString(16).toUpperCase()).join('')
      : encodeURIComponent(ch)).join('');
  }

  // 输入店铺首页链接，返回按销量降序的店铺搜索页；有搜索词时走店内搜索页
  function salesUrl(input, keyword = '') {
    const shop = new URL(input);
    if (!/\.(tmall|taobao)\.com$/.test(shop.hostname)) throw new Error('不是天猫或淘宝店铺链接');
    const word = keyword.trim();
    return word
      ? `${shop.origin}/view_shop.htm?search=y&orderType=hotsell_desc&keyword=${encodeKeyword(word)}`
      : `${shop.origin}/search.htm?orderType=hotsell_desc`;
  }

  // 搜索词是GBK编码，URLSearchParams会按UTF-8解坏，所以比较编码后的原文；空格可能被写成+
  const rawKeyword = url => (new URL(url).search.match(/[?&]keyword=([^&]*)/)?.[1] || '').replace(/\+/g, '%20').toUpperCase();

  // 列表是页面用JSONP脚本请求 /i/asynSearch.htm 拿到的HTML片段
  // 页面每个请求都会过这里，地址写法怪也不能抛错，否则会弄坏页面自己的请求
  const isListRequest = (url, pageUrl) => {
    try {
      const u = new URL(url, pageUrl);
      return u.pathname === '/i/asynSearch.htm' && u.searchParams.get('orderType') === 'hotsell_desc';
    } catch (e) { return false; }
  };

  // 商品按片段里的顺序就是销量名次
  function parseList(html, doc) {
    const template = doc.createElement('template');
    template.innerHTML = html;
    // 店铺编号和卖家编号：Codex实测能读到的版本是先找同名隐藏字段，没有再找「shop_id: 123」这种写法
    const id = name => template.content.querySelector(`[name="${name}"]`)?.getAttribute('value') ||
      html.match(new RegExp(name + '["\'\\s]*[:=]["\'\\s]*(\\d+)', 'i'))?.[1] || null;
    const list = template.content.querySelector('.J_TItems');
    const empty = html.includes('没找到符合条件的商品');
    // 名次按卡片在列表里的位置算；个别卡片没有商品链接就跳过它，不影响其他名次。活动最多取前20名
    const items = [];
    [...(list ? list.querySelectorAll('dl.item') : [])].slice(0, 20).forEach((card, i) => {
      const a = card.querySelector('a.item-name');
      const link = a && new URL(a.getAttribute('href') || '', 'https://detail.tmall.com/');
      if (!link?.searchParams.get('id')) return;
      const img = card.querySelector('dt img');
      const src = img?.getAttribute('data-ks-lazyload') || img?.getAttribute('src') || '';
      items.push({rank: i + 1, itemId: link.searchParams.get('id'), title: a.textContent.trim(), sourceUrl: link.href,
        priceText: card.querySelector('.c-price')?.textContent.trim() || '', imageUrl: src && new URL(src, 'https://x/').href});
    });
    // 片段里既没有商品也没有「没找到」提示，说明淘宝改了结构，不能当成空榜
    const status = items.length ? 'ok' : empty ? 'empty' : 'unknown_layout';
    return {status, shopId: id('shop_id'), sellerId: id('seller_id'), items};
  }

  // 页面跳转后再核对一次：数字店铺链接会跳到品牌域名，搜索词可能在跳转中丢掉
  function checkList(list, requestedUrl, landedUrl) {
    if (list.status !== 'ok') return list;
    const wantId = new URL(requestedUrl).hostname.match(/^shop(\d+)\./)?.[1];
    if (!list.shopId || (wantId && wantId !== list.shopId)) return {status: 'shop_mismatch', shopId: list.shopId};
    if (rawKeyword(requestedUrl) !== rawKeyword(landedUrl)) return {status: 'keyword_lost'};
    return list;
  }

  const api = {salesUrl, isListRequest, parseList, checkList};
  if (typeof module !== 'undefined') module.exports = api;
  else root.TPMShop = api;
})(typeof self !== 'undefined' ? self : globalThis);

// 在浏览器里打开 shop-reader-browser.html 运行：列表解析要用DOM，hook要包页面的JSONP回调。
// 片段结构照实测记下的写（开头注释带店铺编号，.J_TItems 下 dl.item），商品是假的。
const card = id => `<dl class="item"><dt><img data-ks-lazyload="//img.alicdn.com/${id}.jpg"></dt><dd>` +
  `<a class="item-name J_TGoldData" href="//detail.tmall.com/item.htm?id=${id}&amp;spm=a1z10">商品${id}</a><span class="c-price">123.45</span></dd></dl>`;
const listing = '<!-- shop_id: 1001 seller_id: 2002 --><div class="J_TItems">' + [...Array(12)].map((_, i) => card(100 + i)).join('') + '</div>';
const results = [];
const check = (name, ok) => results.push((ok ? 'PASS ' : 'FAIL ') + name);

(async () => {
  const list = TPMShop.parseList(listing, document);
  check('12张卡片都读出来，名次按片段顺序', list.items.length === 12 && list.items[0].rank === 1 && list.items[11].itemId === '111');
  check('读出店铺编号和卖家编号', list.shopId === '1001' && list.sellerId === '2002');
  check('商品链接完整保留入口参数', list.items[0].sourceUrl === 'https://detail.tmall.com/item.htm?id=100&spm=a1z10');
  const hidden = '<input name="shop_id" type="hidden" value="68491548"><input name="seller_id" type="hidden" value="749391658"><div class="J_TItems">' + card(1) + '</div>';
  const h = TPMShop.parseList(hidden, document);
  check('店铺编号写在隐藏字段里也读得到', h.shopId === '68491548' && h.sellerId === '749391658');
  const many = TPMShop.parseList('<div class="J_TItems">' + [...Array(25)].map((_, i) => card(200 + i)).join('') + '</div>', document);
  check('选前20名时能读到20个', many.items.length === 20 && many.items[19].rank === 20);
  const broken = TPMShop.parseList('<div class="J_TItems"><dl class="item"><dd>没有链接</dd></dl>' + card(301) + '</div>', document);
  check('缺链接的卡片跳过，后面的名次不变', broken.items.length === 1 && broken.items[0].rank === 2 && broken.status === 'ok');
  check('搜索无结果', TPMShop.parseList('<strong>没找到符合条件的商品,换个条件或关键词试试吧。</strong>', document).status === 'empty');
  check('结构认不出来时不当成空榜', TPMShop.parseList('<div>别的东西</div>', document).status === 'unknown_layout');

  // 模拟页面发JSONP：先定义回调，再插脚本（type设成json不会真的去请求）
  window.jsonp123 = html => html.length;
  const script = document.createElement('script');
  script.type = 'application/json';
  script.src = '/i/asynSearch.htm?orderType=hotsell_desc&callback=jsonp123';
  document.body.append(script);
  await new Promise(r => setTimeout(r, 0));
  const back = window.jsonp123(listing);
  check('页面回调拿到的参数和返回值不变', back === listing.length);
  check('hook读到了列表并记下所在页面', window.__tpmShopList?.items.length === 12 && window.__tpmShopList.page === location.href);
  check('回调用过一次后还原成页面自己的函数', window.jsonp123.toString().includes('html.length'));
  window.__tpmShopList = null;
  window.testListing = listing;
  await fetch('/i/asynSearch.htm?orderType=hotsell_desc&callback=jsonp9');
  await new Promise(r => setTimeout(r, 50));
  check('用fetch取列表时也读到了', window.__tpmShopList?.items.length === 12 && window.__tpmShopList.shopId === '1001');
  document.getElementById('result').textContent = results.join('\n');
})();

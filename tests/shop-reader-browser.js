document.getElementById('run').onclick = async () => {
  const result = document.getElementById('result');
  const fixture = document.getElementById('fixture');
  const lines = [];
  const assert = (ok, why) => { if (!ok) throw new Error(why); };
  async function check(name, fn) {
    try { await fn(); lines.push('PASS ' + name); }
    catch (e) { lines.push('FAIL ' + name + '：' + e.message); }
  }
  // 与店铺发起的JSONP同形。惰性脚本标签不联网，页面回调由测试主动调用。
  async function deliver(fragment) {
    const script = document.createElement('script');
    script.type = 'application/json';
    const callback = 'jsonp123';
    window[callback] = function (value) { assert(value === fragment, '原始回调参数被改变'); return 123; };
    script.src = '/i/asynSearch.htm?search=y&orderType=hotsell_desc&callback=' + callback;
    fixture.append(script);
    await Promise.resolve();
    assert(window[callback](fragment) === 123, '原始回调返回值被改变');
    script.remove();
    delete window[callback];
    return window.TPMReadShopPage();
  }
  function card(id) {
    return '<dl class="item"><dt><img data-ks-lazyload="//img.alicdn.com/test.jpg"></dt><dd><a class="item-name J_TGoldData" href="//detail.tmall.com/item.htm?id=' +
      id + '&amp;spm=test">测试商品' + id + '</a><span class="c-price">123.45</span></dd></dl>';
  }
  const listing = '<!-- shop_id: 1001 --><div class="J_TItems">' +
    Array.from({length: 11}, (_, i) => card(100 + i)).join('') + '</div><aside>' + card(999) + '</aside>';
  window.__tpmShopList = null;
  await check('页面已有商品元素但没有网络响应时等待', () => {
    fixture.innerHTML = listing;
    assert(window.TPMReadShopPage().status === 'loading', '使用了页面卡片');
    fixture.replaceChildren();
  });
  await check('截取并解析返回片段，保留前十的原始次序和链接', async () => {
    const page = await deliver(listing);
    assert(page.status === 'ready' && page.responseShopId === '1001', '接口身份未读到');
    assert(page.snapshot.cards.map(c => c.itemId).join() === '100,101,102,103,104,105,106,107,108,109', '次序错误');
    assert(page.snapshot.cards[0].sourceUrl.endsWith('&spm=test'), '原链接参数丢失');
    assert(page.snapshot.cards[0].priceText === '123.45' && page.snapshot.cards[0].salesText === '', '字段错误');
  });
  await check('零结果、短榜和未知结构分别处理', async () => {
    const header = '<!-- shop_id: 1001 -->';
    const empty = await deliver(header + '<strong>没找到符合条件的商品,换个条件或关键词试试吧。</strong>');
    assert(empty.complete && empty.snapshot.cards.length === 0, '有效空结果识别失败');
    const short = await deliver(header + '<div class="J_TItems">' + card(100) + '</div>');
    assert(short.complete && short.snapshot.cards.length === 1, '短榜识别失败');
    assert((await deliver(header + '<div class="J_TItems"><article>新版卡片</article></div>')).status === 'unsupported_layout', '未知结构误报为空');
  });
  await check('隐藏的验证提示不影响已加载的响应，可见分段验证或登录则停止', async () => {
    fixture.innerHTML = '<div class="hidden">请拖动滑块</div>';
    assert((await deliver(listing)).status === 'ready', '误判隐藏验证');
    fixture.innerHTML = '<p>请完成<span>验证</span></p>';
    assert(window.TPMReadShopPage().status === 'verification_required', '漏判分段验证');
    fixture.innerHTML = '<p>扫码登录</p>';
    assert(window.TPMReadShopPage().status === 'login_required', '漏判登录');
  });
  fixture.replaceChildren();
  result.textContent = lines.join('\n');
};

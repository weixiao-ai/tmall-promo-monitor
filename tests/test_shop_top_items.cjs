const test = require('node:test');
const assert = require('node:assert/strict');
const shop = require('../extension/shop-top-items.js');

test('店铺首页和搜索页识别同一编号，完整保留用户提供的入口', () => {
  const url = 'https://shop68491548.taobao.com/search.htm?orderType=hotsell_desc&spm=a.test';
  assert.deepEqual(shop.identifyShop(url), {
    url, shopId: '68491548', host: 'shop68491548.taobao.com', needsPageIdentity: false,
  });
  assert.equal(shop.identifyShop('https://shop68491548.taobao.com/').shopId, '68491548');
  assert.equal(shop.identifyShop('https://olay.tmall.com/search.htm').shopId, null);
});

const snapshot = () => ({
  pageUrl: 'https://shop68491548.taobao.com/search.htm?orderType=hotsell_desc',
  shop: {shopId: '68491548', sellerId: '749391658', name: 'OLAY官方旗舰店'},
  sort: {text: '销量', selected: true, direction: 'desc', periodText: ''},
  cards: [
    {placement: 'recommendation', itemId: '999', title: '推荐商品'},
    {placement: 'listing', itemId: '101', title: '精华套装', sourceUrl: 'https://detail.tmall.com/item.htm?id=101&spm=full.entry', priceText: '券后 ¥199起', salesText: '已售1万+', imageUrl: 'https://img.alicdn.com/a.jpg'},
    {placement: 'listing', itemId: '102', title: '面霜', sourceUrl: 'https://detail.tmall.com/item.htm?id=102', priceText: '¥299', salesText: '已售9000+', imageUrl: 'https://img.alicdn.com/b.jpg'},
  ],
});

test('按页面销量排序保留原顺序、文案与完整链接，推荐位不参与排名', () => {
  const result = shop.readRanking(snapshot(), 10);
  assert.equal(result.status, 'partial');
  assert.deepEqual(result.items.map(x => [x.rank, x.itemId, x.priceText, x.salesText]), [
    [1, '101', '券后 ¥199起', '已售1万+'], [2, '102', '¥299', '已售9000+'],
  ]);
  assert.equal(result.items[0].sourceUrl, 'https://detail.tmall.com/item.htm?id=101&spm=full.entry');
  assert.equal(result.sort.period, 'unknown');
  assert.equal(result.shop.shopId, '68491548');
});

test('URL写销量不等于页面已按销量排序，登录或验证时不返回商品', () => {
  const cases = [
    [{sort: {text: '综合', selected: true, direction: 'desc'}}, 'sales_sort_unconfirmed'],
    [{sort: {text: '销量', selected: false, direction: 'desc'}}, 'sales_sort_unconfirmed'],
    [{sort: {text: '销量', selected: true, direction: 'asc'}}, 'sales_sort_unconfirmed'],
    [{gate: 'login_required'}, 'login_required'],
    [{gate: 'verification_required'}, 'verification_required'],
    [{shop: {shopId: '222', name: '另一家店'}}, 'shop_identity_mismatch'],
  ];
  for (const [changes, status] of cases) {
    const result = shop.readRanking({...snapshot(), ...changes});
    assert.equal(result.status, status);
    assert.deepEqual(result.items, []);
  }
});

test('证据仅保留商品白名单字段；可疑链接不外带、不补位，特殊商品原样保留', () => {
  const s = snapshot();
  s.shop.nickname = 'not-for-output';
  s.cards = [
    {...s.cards[1], title: '会员入会礼小样', nickname: 'not-for-output', address: 'not-for-output'},
    {...s.cards[2], sourceUrl: 'https://detail.tmall.com/item.htm?id=102&token=not-for-output'},
    {...s.cards[2], itemId: '103', sourceUrl: 'https://detail.tmall.com/item.htm?id=103'},
  ];
  const result = shop.readRanking(s, 2);
  assert.equal(result.status, 'partial');
  assert.deepEqual(result.items.map(x => x.itemId), ['101']);
  assert.equal(result.items[0].title, '会员入会礼小样');
  assert.equal(JSON.stringify(result).includes('not-for-output'), false);
  assert.equal(result.rejectedCount, 1);
});

const afternoon = Date.parse('2026-11-20T08:30:00Z'); // 北京时间16:30，离定时采集足够远
const readyState = () => ({});
test('试读遵守正常开页、8秒间隔、定时前后30分钟与采集互斥', () => {
  assert.equal(shop.trialAccess(afternoon, readyState()).status, 'allowed');
  for (const time of ['2026-11-20T03:30:00Z', '2026-11-20T04:30:00Z', '2026-11-20T12:00:00Z', '2026-11-19T16:00:00Z'])
    assert.equal(shop.trialAccess(Date.parse(time), readyState()).status, 'scheduled_window');
  assert.equal(shop.trialAccess(afternoon, {...readyState(), running: {beat: afternoon}}).status, 'collection_running');
  assert.equal(shop.trialAccess(afternoon, {}).status, 'allowed');
  assert.equal(shop.trialAccess(afternoon, {lastOpen: afternoon - 7999}).status, 'page_interval');
  assert.equal(shop.trialAccess(afternoon, {lastOpen: afternoon - 8000}).status, 'allowed');
});

function fakeBrowser(frames) {
  let time = afternoon;
  const output = {pages: [], records: []};
  const ports = {
    now: () => time, state: async () => readyState(),
    record: async event => output.records.push(event),
    open: async url => { output.pages.push(url); return 7; },
    read: async () => frames.shift() || {status: 'loading'},
    sleep: async ms => { time += ms; },
  };
  return {ports, output};
}
test('一次试读只开一页，首次登录或验证即结束，后面的正常数据不能把拦截覆盖', async () => {
  for (const status of ['login_required', 'verification_required']) {
    const {ports, output} = fakeBrowser([{status}, {status: 'ready', snapshot: snapshot()}]);
    const result = await shop.runTrial(snapshot().pageUrl, ports);
    assert.equal(result.status, status);
    assert.deepEqual(result.items, []);
    assert.equal(output.pages.length, 1);
    assert.equal(output.records[0].status, 'planned');
    assert.equal(output.records[0].plannedPages, 1);
    assert.equal(output.records.at(-1).status, status);
  }
});

test('试读前门禁不通过就不开页；浏览器出错只记录固定错误码，不记录原异常', async () => {
  const blocked = fakeBrowser([]);
  blocked.ports.state = async () => ({...readyState(), running: {beat: afternoon}});
  assert.equal((await shop.runTrial(snapshot().pageUrl, blocked.ports)).status, 'collection_running');
  assert.equal(blocked.output.pages.length, 0);
  const failed = fakeBrowser([]);
  failed.ports.read = async () => { throw new Error('not-for-output'); };
  assert.equal((await shop.runTrial(snapshot().pageUrl, failed.ports)).status, 'read_failed');
  assert.equal(JSON.stringify(failed.output.records).includes('not-for-output'), false);
});

test('加载期间开始定时采集或电脑睡眠，试读中断且不重新开页', async () => {
  const busy = fakeBrowser([{status: 'loading'}, {status: 'ready', snapshot: snapshot()}]);
  let checks = 0;
  busy.ports.state = async () => ++checks > 1 ? {...readyState(), running: {beat: afternoon}} : readyState();
  assert.equal((await shop.runTrial(snapshot().pageUrl, busy.ports)).status, 'collection_running');
  assert.equal(busy.output.pages.length, 1);
  const slept = fakeBrowser([{status: 'loading'}, {status: 'ready', snapshot: snapshot()}]);
  const sleep = slept.ports.sleep;
  slept.ports.sleep = () => sleep(15000);
  assert.equal((await shop.runTrial(snapshot().pageUrl, slept.ports)).status, 'interrupted');
  assert.equal(slept.output.pages.length, 1);
});

test('先加载两条再加载十条时等待完整结果，预算记录先于开页且无上传接口', async () => {
  const full = snapshot();
  full.cards = Array.from({length: 10}, (_, i) => ({...full.cards[1], itemId: String(101 + i), sourceUrl: `https://detail.tmall.com/item.htm?id=${101 + i}`}));
  const {ports, output} = fakeBrowser([{status: 'ready', responseShopId: full.shop.shopId, snapshot: snapshot()},
    {status: 'ready', responseShopId: full.shop.shopId, snapshot: full}]);
  const open = ports.open;
  ports.open = url => { assert.equal(output.records[0].plannedPages, 1); return open(url); };
  const result = await shop.runTrial(snapshot().pageUrl, ports);
  assert.equal(result.status, 'ok');
  assert.deepEqual(result.items.map(x => x.itemId), ['101','102','103','104','105','106','107','108','109','110']);
  assert.equal(output.pages.length, 1);
});

test('拒绝商品页、登录页、站外仿冒域名与带账号凭据的入口，不把卖家编号当店铺编号', () => {
  for (const url of [
    'https://detail.tmall.com/item.htm?id=123', 'https://login.taobao.com/',
    'https://shop68491548.taobao.com.evil.example/', 'https://evil.tmall.com@evil.example/',
    'http://shop68491548.taobao.com/', 'https://shop68491548.taobao.com:8443/',
    'https://olay.tmall.com/?token=private', 'https://olay.tmall.com/?sid=private',
    'https://user:private@olay.tmall.com/', 'https://olay.tmall.com/cart.htm',
  ]) assert.throws(() => shop.identifyShop(url), {message: 'invalid_shop_url'});
  assert.equal(shop.identifyShop('https://olay.tmall.com/?user_number_id=749391658').shopId, null);
});

test('正常输入店铺就打开销量页，净水器按页面的GBK编码，空词读全店', () => {
  assert.equal(shop.salesUrl('https://shop68491548.taobao.com/', ''), 'https://shop68491548.taobao.com/search.htm?orderType=hotsell_desc');
  const url = shop.salesUrl('https://xiaomi.tmall.com/', '净水器');
  assert.ok(url.includes('keyword=%BE%BB%CB%AE%C6%F7'));
  assert.equal(new URL(url).searchParams.get('orderType'), 'hotsell_desc');
  assert.equal(new URL(url).hostname, 'xiaomi.tmall.com');
});

test('截取页面真实的asynSearch JSONP响应，只接收本站销量第一页', () => {
  const url = 'https://xiaomi.tmall.com/i/asynSearch.htm?search=y&orderType=hotsell_desc&callback=jsonp123&keyword=%BE%BB%CB%AE%C6%F7';
  const page = shop.salesUrl('https://xiaomi.tmall.com/', '净水器');
  assert.equal(shop.isListResponse(url, page), true);
  for (const other of [url.replace('xiaomi.', 'another.'), url.replace('hotsell_desc', 'default'), url.replace('asynSearch', 'asyn'), url + '&pageNo=2', url.replace('%BE%BB', '%C9%CC')]) {
    assert.equal(shop.isListResponse(other, page), false);
  }
  const fragment = '<!-- shop_id: 1234 --><div class="J_TItems"></div>';
  assert.equal(shop.decodeListBody('jsonp123(' + JSON.stringify(fragment) + ');', 'jsonp123'), fragment);
  assert.equal(shop.decodeListBody('jsonp200(' + JSON.stringify(fragment) + ');', 'jsonp123'), null);
  assert.equal(shop.decodeListBody('jsonp123(window.alert());', 'jsonp123'), null);
});

test('详情首屏优惠按接口分组类型保留已享受与可再享，不按优惠文字猜状态', () => {
  const readCouponRows = require('../extension/coupon-rows.js');
  const infos = [
    {type: 'DAILY_COUPON', hitCanBeEnjoyedAgainAbTest: 'true', items: [
      {text: ['其他摘要'], detail4Text: [{type: 'TEXT', text: '领测试补贴12元'}]},
      {text: ['测试赠品']},
    ]},
    {type: 'CAN_BE_ENJOYED_AGAIN', items: [{text: ['优惠甲','优惠乙']}]},
  ];
  assert.deepEqual(readCouponRows({extensionInfoVO: {infos}}), [
    {label: '已享受', items: ['领测试补贴12元', '测试赠品']},
    {label: '可再享', items: ['优惠甲,优惠乙']},
  ]);
  assert.deepEqual(readCouponRows({}), []);
});

test('跳转丢失搜索词或响应没有店铺编号时，不返回全店结果', async () => {
  const page = {status: 'ready', responseShopId: '68491548', snapshot: snapshot(), complete: true};
  const input = shop.salesUrl('https://olay.tmall.com/', '净水器');
  const mismatch = await shop.runTrial(input, fakeBrowser([page]).ports);
  assert.equal(mismatch.status, 'keyword_mismatch');
  const missing = await shop.runTrial('https://olay.tmall.com/', fakeBrowser([{...page, responseShopId: null}]).ports);
  assert.equal(missing.status, 'shop_identity_unconfirmed');
});

test('完整响应不足10件时，显示实际条数并直接结束', async () => {
  for (const [cards, status] of [[[], 'empty_list'], [snapshot().cards, 'short_list']]) {
    const snap = {...snapshot(), cards};
    const result = await shop.runTrial(snap.pageUrl, fakeBrowser([{status: 'ready', responseShopId: snap.shop.shopId, snapshot: snap, complete: true}]).ports);
    assert.equal(result.status, status);
  }
});

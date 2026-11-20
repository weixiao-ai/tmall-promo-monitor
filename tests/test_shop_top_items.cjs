// 店铺销量榜和优惠行新读法的纯函数测试。列表解析要用浏览器的DOM，在 shop-reader-browser.html 里测。
const test = require('node:test');
const assert = require('node:assert/strict');
const shop = require('../extension/shop-top-items.js');
const readCouponRows = require('../extension/coupon-rows.js');

test('店铺链接拼成销量页，搜索词按GBK编码', () => {
  assert.equal(shop.salesUrl('https://shop68491548.taobao.com/'), 'https://shop68491548.taobao.com/search.htm?orderType=hotsell_desc');
  // 「净水器」的GBK编码是实测时页面自己提交的值
  assert.equal(shop.salesUrl('https://xiaomi.tmall.com/', '净水器'),
    'https://xiaomi.tmall.com/view_shop.htm?search=y&orderType=hotsell_desc&keyword=%BE%BB%CB%AE%C6%F7');
  assert.throws(() => shop.salesUrl('https://example.com/'));
});

test('只认销量排序的列表请求', () => {
  const page = 'https://olay.tmall.com/search.htm?orderType=hotsell_desc';
  assert.equal(shop.isListRequest('/i/asynSearch.htm?orderType=hotsell_desc&callback=jsonp12', page), true);
  assert.equal(shop.isListRequest('/i/asynSearch.htm?orderType=default&callback=jsonp12', page), false);
});

test('数字店铺链接跳到品牌域名后用列表里的店铺编号核对，搜索词丢了不算数', () => {
  const list = {status: 'ok', shopId: '68491548', items: [{rank: 1}]};
  const asked = 'https://shop68491548.taobao.com/search.htm?orderType=hotsell_desc';
  assert.equal(shop.checkList(list, asked, 'https://olay.tmall.com/search.htm?orderType=hotsell_desc'), list);
  assert.equal(shop.checkList({...list, shopId: '1'}, asked, asked).status, 'shop_mismatch');
  const word = shop.salesUrl('https://xiaomi.tmall.com/', '净水器');
  assert.equal(shop.checkList(list, word, 'https://xiaomi.tmall.com/view_shop.htm?search=y&orderType=hotsell_desc').status, 'keyword_lost');
});

test('优惠行：按分组类型分成已享受和可再享，横幅排在已享受前面', () => {
  const components = {
    promotionBannerVO: {promotionBannerVOList: [{price: '1000', promotionTitle: '首单礼金', promotionSubTitle: '即时可用'}]},
    extensionInfoVO: {infos: [
      {type: 'DAILY_COUPON', hitCanBeEnjoyedAgainAbTest: 'true', items: [
        {text: ['摘要'], detail4Text: [{text: '超级立减43元'}]}, {text: ['送赠品']}]},
      {type: 'CAN_BE_ENJOYED_AGAIN', items: [{text: ['奢礼金可抵']}]},
    ]},
  };
  assert.deepEqual(readCouponRows(components), [
    {label: '已享受', items: ['¥1000 首单礼金 即时可用', '超级立减43元', '送赠品']},
    {label: '可再享', items: ['奢礼金可抵']},
  ]);
});

test('优惠行：页面没分到两行显示的实验时返回null，不当成没有优惠', () => {
  assert.equal(readCouponRows({extensionInfoVO: {infos: [{type: 'DAILY_COUPON', items: [{text: ['送赠品']}]}]}}), null);
  assert.deepEqual(readCouponRows({extensionInfoVO: {infos: [{type: 'DAILY_COUPON', hitCanBeEnjoyedAgainAbTest: 'true', items: []}]}}), []);
});

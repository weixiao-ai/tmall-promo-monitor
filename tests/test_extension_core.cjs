// 扩展核心逻辑测试：Cookie昵称解码、adjust补全空价SKU、中断续采计算、hook.js JSONP截留与隐私剔除。
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const helpers = require('../extension/page-helpers.js');

test('Cookie昵称解码兼容百分号编码、\\uXXXX转义和非法转义', () => {
  assert.equal(helpers.decodeCookieNick('%5Cu5F20%5Cu4E09'), '张三');
  assert.equal(helpers.decodeCookieNick('\\u5f20\\u4e09'), '张三');
  assert.equal(helpers.decodeCookieNick('tb_user\\x20test'), 'tb_user\\x20test');
  assert.equal(helpers.decodeCookieNick(''), '');
});

test('adjust接口补全首屏空价SKU，不覆盖已有价格，不同商品不混入', () => {
  const ssr = {
    item: {itemId: '538766297543'},
    skuCore: {
      sku2info: {
        '1001': {price: {priceMoney: '50500', priceTitle: '优惠前'}, subPrice: null},
        '1002': {price: null, subPrice: null},
      },
    },
  };
  const adjust = {
    itemId: '538766297543',
    sku2info: {
      '1001': {price: {priceMoney: '99900'}, subPrice: {priceMoney: 42900, priceTitle: '店铺优惠后'}},
      '1002': {price: {priceMoney: '60000'}, subPrice: {priceMoney: '51000'}},
    },
  };
  const {res, filledSkus} = helpers.mergeAdjustData(ssr, adjust);
  assert.equal(filledSkus, 2);
  // 首屏已有price不被覆盖，只补缺的subPrice
  assert.equal(res.skuCore.sku2info['1001'].price.priceMoney, '50500');
  assert.equal(res.skuCore.sku2info['1001'].subPrice.priceMoney, 42900);
  // 空价SKU被补全
  assert.equal(res.skuCore.sku2info['1002'].price.priceMoney, '60000');
  assert.equal(res.skuCore.sku2info['1002'].subPrice.priceMoney, '51000');

  // 切换页面残留的旧商品adjust不能混入
  const wrong = helpers.mergeAdjustData(ssr, {...adjust, itemId: '999999999'});
  assert.equal(wrong.filledSkus, 0);
  assert.equal(wrong.res.skuCore.sku2info['1002'].price, null);
});

test('中断后计算剩余未采商品，跳过已complete和partial的项', () => {
  const rows = [
    {watch_id: 'w001'}, {watch_id: 'w002'}, {watch_id: 'w003'}, {watch_id: 'w004'},
  ];
  const products = [
    {watch_id: 'w001', status: 'complete'},
    {watch_id: 'w002', status: 'partial'},
    {watch_id: 'w003', status: 'verification_required'},
    {watch_id: 'w004', status: 'skipped_batch_stopped'},
  ];
  assert.deepEqual(helpers.remainingRows(rows, products).map(r => r.watch_id), ['w003', 'w004']);
});

test('hook.js 在商品页通过JSONP截留getdesc与adjust，且剔除收货地址和账号提示', () => {
  const code = fs.readFileSync(path.join(__dirname, '../extension/hook.js'), 'utf8');
  let observerCb = null;
  class FakeMutationObserver {
    constructor(cb) { observerCb = cb; }
    observe() {}
  }
  class FakeXHR {
    open() {}
    send() {}
    addEventListener() {}
  }
  const sandbox = {
    URL,
    Set,
    Object,
    Array,
    JSON,
    String,
    location: {hostname: 'detail.tmall.com', href: 'https://detail.tmall.com/item.htm?id=538766297543'},
    document: {},
    MutationObserver: FakeMutationObserver,
    XMLHttpRequest: FakeXHR,
    fetch: () => Promise.resolve({clone: () => ({text: () => Promise.resolve('')})}),
  };
  sandbox.window = sandbox;
  vm.runInNewContext(code, sandbox);

  // 模拟页面挂上JSONP回调并插入<script src="...mtop.taobao.detail.getdesc...">
  let origDescCalled = false;
  sandbox.mtopjsonp1 = arg => { origDescCalled = true; return arg; };
  const descScript = {
    nodeType: 1, tagName: 'SCRIPT',
    src: 'https://h5api.m.tmall.com/h5/mtop.taobao.detail.getdesc/7.0/?callback=mtopjsonp1',
    querySelectorAll: () => [],
  };
  observerCb([{type: 'childList', addedNodes: [descScript]}]);
  sandbox.mtopjsonp1({data: {wdescContent: {pages: ['<img>//img.alicdn.com/a.jpg</img>']}}});
  assert.equal(origDescCalled, true);
  assert.match(sandbox.__tpmDesc, /img\.alicdn\.com\/a\.jpg/);

  // 模拟页面发出pcdetail.data.adjust JSONP，校验隐私字段被剔除
  sandbox.mtopjsonp2 = () => {};
  const adjScript = {
    nodeType: 1, tagName: 'SCRIPT',
    src: 'https://h5api.m.tmall.com/h5/mtop.taobao.pcdetail.data.adjust/1.0/?callback=mtopjsonp2',
    querySelectorAll: () => [],
  };
  observerCb([{type: 'childList', addedNodes: [adjScript]}]);
  sandbox.mtopjsonp2({
    data: {
      item: {itemId: '538766297543'},
      skuCore: {
        sku2info: {
          '1001': {price: {priceMoney: '42900'}, deliveryVO: {address: 'secret'}, headAtmosphereBeltVO: {coupon: 'secret'}},
        },
      },
    },
  });
  assert.equal(sandbox.__tpmAdjust.itemId, '538766297543');
  assert.equal(sandbox.__tpmAdjust.sku2info['1001'].price.priceMoney, '42900');
  assert.equal(sandbox.__tpmAdjust.sku2info['1001'].deliveryVO, undefined);
  assert.equal(sandbox.__tpmAdjust.sku2info['1001'].headAtmosphereBeltVO, undefined);
});

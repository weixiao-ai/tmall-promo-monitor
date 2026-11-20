const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function event() {
  const listeners = [];
  return {addListener: fn => listeners.push(fn), removeListener: fn => { const i = listeners.indexOf(fn); if (i >= 0) listeners.splice(i, 1); },
    emit: (...args) => listeners.forEach(fn => fn(...args)), listeners};
}
function extension(frame, finalUrl) {
  let time = Date.parse('2026-11-20T08:30:00Z');
  const storage = {};
  const opened = [], requests = [];
  const chrome = {
    runtime: {onInstalled: event(), onStartup: event(), onMessage: event()},
    alarms: {onAlarm: event()},
    tabs: {onUpdated: event(), onRemoved: event(),
      create: async ({url}) => { opened.push(url); return {id: 91, url}; },
      get: async () => ({id: 91, url: finalUrl || opened[0]}),
    },
    scripting: {executeScript: async () => [{result: frame}]},
    storage: {local: {
      get: async keys => Object.fromEntries((Array.isArray(keys) ? keys : [keys]).filter(k => k in storage).map(k => [k, structuredClone(storage[k])])),
      set: async values => Object.assign(storage, structuredClone(values)), remove: async key => { delete storage[key]; },
    }},
  };
  class FakeDate extends Date { static now() { return time; } }
  const context = vm.createContext({chrome, URL, Date: FakeDate, console, TextEncoder, TextDecoder,
    setTimeout: fn => { time += 500; queueMicrotask(fn); },
    fetch: (...args) => { requests.push(args); throw new Error('unexpected_network_request'); },
  });
  context.self = context;
  context.importScripts = (...names) => names.forEach(name => {
    if (name === 'config.local.js') { context.TPM_CONFIG = {}; return; } // 不读取真实本机配置
    vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'extension', name), 'utf8'), context, {filename: name});
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'extension/background.js'), 'utf8'), context);
  const message = cmd => new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('no_reply')), 500);
    chrome.runtime.onMessage.emit(cmd, {id: 'own-extension'}, r => { clearTimeout(timer); resolve(r); });
  });
  return {storage, opened, requests, message, chrome};
}

test('面板消息触发一页试读，登录即停止；结果只存扩展，不调用服务器', async () => {
  const e = extension({status: 'login_required'});
  const reply = await e.message({cmd: 'shop-read', url: 'https://shop68491548.taobao.com/search.htm?orderType=hotsell_desc'});
  assert.equal(reply.status, 'login_required');
  assert.equal(e.opened.length, 1);
  assert.equal(e.storage.shopResult.status, 'login_required');
  assert.equal(e.requests.length, 0);
  assert.equal(e.storage.shopExperiments[0].plannedPages, 1);
  assert.equal(e.storage.shopExperiments.at(-1).status, 'login_required');
});

test('数字入口转到品牌域名后，用返回内容的店铺编号核对，不能用卖家编号补上', async () => {
  const url = 'https://shop68491548.taobao.com/search.htm?orderType=hotsell_desc';
  const pageUrl = 'https://olay.tmall.com/search.htm?orderType=hotsell_desc';
  const cards = Array.from({length: 10}, (_, i) => ({
    itemId: String(1000 + i), sourceUrl: 'https://detail.tmall.com/item.htm?id=' + (1000 + i),
    title: '测试商品', placement: 'listing',
  }));
  for (const [shopId, status] of [['68491548', 'ok'], ['123', 'shop_identity_mismatch'], [null, 'shop_identity_unconfirmed']]) {
    const snapshot = {pageUrl, cards, shop: {shopId, sellerId: '68491548'},
      sort: {text: '销量', selected: true, direction: 'desc'}};
    const e = extension({status: 'ready', responseShopId: shopId, snapshot}, pageUrl);
    const result = await e.message({cmd: 'shop-read', url});
    assert.equal(result.status, status);
    assert.equal(e.opened.length, 1);
    assert.equal(result.items.length, status === 'ok' ? 10 : 0);
  }
});

test('店铺跳至验证页时记录验证状态并结束', async () => {
  const e = extension({status: 'verification_required'}, 'https://sec.taobao.com/_____tmd_____/punish');
  const r = await e.message({cmd: 'shop-read', url: 'https://olay.tmall.com/'});
  assert.equal(r.status, 'verification_required');
  assert.equal(e.opened.length, 1);
});

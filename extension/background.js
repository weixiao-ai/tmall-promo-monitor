// 天猫竞品采集：在正常打开的Chrome里按时打开商品页，读页面数据和首屏截图，上传到服务器。
// 不控制浏览器、不改页面，登录就是这个Chrome里本人扫码的登录。遇到登录页或验证就停下这一轮，不自己处理。
importScripts('config.local.js');
const CFG = self.TPM_CONFIG || {};
const SLOTS = [[0, 30], [12, 0], [20, 30]];  // 北京时间
const LATE_LIMIT = 15 * 60e3;                 // 浏览器晚开超过15分钟，这个时段就不补了
const NICK_COOKIES = ['tracknick', 'dnk', 'lgc', '_nk_', 'lid'];

/* ---------- 小工具 ---------- */
// 电脑睡眠时计时器停住，醒来后接着跑。等待比预期多出30秒以上，就当作中途睡过一次，这一轮停下按中断上报，
// 不能把睡醒后读到的半截页面当成登录问题（11-15 12:00和20:30两轮就是这样被误报的）
class Slept extends Error {}
const sleep = async ms => {
  const t = Date.now();
  await new Promise(r => setTimeout(r, ms));
  if (Date.now() - t > ms + 30e3) throw new Slept('电脑中途睡眠');
};
const bjKey = t => new Date(t + 8 * 3600e3).toISOString().slice(0, 16).replace('T', ' ');
const utcRunId = () => new Date().toISOString().replace(/[-:]/g, '').slice(0, 15) + 'Z';
async function log(msg) {
  const line = `${bjKey(Date.now())} ${msg}`;
  const {logs = []} = await chrome.storage.local.get('logs');
  logs.unshift(line);
  await chrome.storage.local.set({logs: logs.slice(0, 80)});
}
const hex = buf => [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, '0')).join('');
let hmacKey;
async function key() {
  if (!hmacKey) {
    const raw = new Uint8Array((CFG.key || '').match(/../g).map(h => parseInt(h, 16)));
    hmacKey = await crypto.subtle.importKey('raw', raw, {name: 'HMAC', hash: 'SHA-256'}, false, ['sign']);
  }
  return hmacKey;
}
// 请求签名：时间戳、方法、路径、请求体哈希，服务器用同一把密钥核对（collector/ingest.py）
async function call(method, path, payload) {
  const body = payload ? new TextEncoder().encode(JSON.stringify(payload)) : new Uint8Array();
  const ts = String(Math.floor(Date.now() / 1000));
  const bodyHash = hex(await crypto.subtle.digest('SHA-256', body));
  const sig = hex(await crypto.subtle.sign('HMAC', await key(), new TextEncoder().encode(`${ts}\n${method}\n${path}\n${bodyHash}`)));
  const t0 = Date.now();
  let r;
  try {
    r = await fetch(CFG.server + path, {method, body: payload ? body : undefined,
      headers: {'Content-Type': 'application/json', 'X-Ts': ts, 'X-Sig': sig}});
  } catch (e) {
    if (Date.now() - t0 > 60e3) throw new Slept('电脑中途睡眠，上传没发出去');
    throw e;
  }
  const j = await r.json().catch(() => ({}));
  // 请求发出后电脑睡着，醒来才送到服务器，签名已经过期
  if (!r.ok && Date.now() - t0 > 60e3) throw new Slept(`电脑中途睡眠，上传被拒（服务器${r.status}）`);
  if (!r.ok) throw new Error(`服务器${r.status} ${j.error || ''}`);
  return j;
}

/* ---------- 定时 ---------- */
function nextSlot(now = Date.now()) {
  const d = new Date(now + 8 * 3600e3);
  const times = [];
  for (const add of [0, 1]) for (const [h, m] of SLOTS)
    times.push(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate() + add, h, m) - 8 * 3600e3);
  return Math.min(...times.filter(t => t > now + 1000));
}
async function schedule() {
  const when = nextSlot();
  await chrome.alarms.create('slot', {when});
  await chrome.storage.local.set({nextSlot: when});
}
// 上一轮跑到一半Chrome后台被关掉（电脑睡眠时常见），没有发结束标记：补报成中断，服务器和飞书才知道这一轮没跑完
const STALE = 20 * 60e3;
async function recover() {
  const {running} = await chrome.storage.local.get('running');
  if (!running || Date.now() - (running.beat || running) < STALE) return;
  chrome.power.releaseKeepAwake();
  if (running.runId) {
    try {
      await call('POST', '/api/ingest/finish', {run_id: running.runId, stopped: 'interrupted',
        products: (running.ids || []).map(w => ({watch_id: w}))});
      await log(`${running.runId} 那一轮中途停了（电脑睡眠或Chrome关闭），已补报中断`);
    } catch (e) { await log(`补报中断失败：${e.message}`); }
  }
  await chrome.storage.local.remove('running');
}
chrome.runtime.onInstalled.addListener(schedule);
chrome.runtime.onStartup.addListener(async () => { await schedule(); await recover(); });
chrome.alarms.onAlarm.addListener(async a => {
  if (a.name !== 'slot') return;
  const {nextSlot: planned = a.scheduledTime} = await chrome.storage.local.get('nextSlot');
  await schedule();
  await recover();
  if (Date.now() - planned > LATE_LIMIT) { await log(`错过了 ${bjKey(planned)} 这一轮（浏览器当时没开），不补采`); return; }
  const {lastSlot} = await chrome.storage.local.get('lastSlot');
  if (lastSlot === planned) return;  // 每个时段只采一次
  await chrome.storage.local.set({lastSlot: planned});
  runRound({reason: `定时 ${bjKey(planned)}`});
});

/* ---------- 在商品页里运行的读取函数（整段传进页面执行，不能引用外面的变量） ---------- */
function readPage() {
  const text = document.body ? document.body.innerText || '' : '';
  const verify = /请拖动.*滑块|拖动滑块|滑动验证|请完成.*验证|访问验证|验证失败|请输入验证码|安全验证/.test(text)
    || !!document.querySelector('#nocaptcha, .nc-container, iframe[src*="captcha"], iframe[src*="punish"]');
  const res = window.__ICE_APP_CONTEXT__?.loaderData?.home?.data?.res || null;
  // 收货地址、账号专属提示不带出页面
  const clean = res ? JSON.parse(JSON.stringify(res, (k, v) => (k === 'deliveryVO' || k === 'headAtmosphereBeltVO') ? undefined : v)) : null;
  const rows = [];
  for (const lab of document.querySelectorAll('[class*="enjoyedLabel"]')) {
    const label = (lab.innerText || '').replace(/[:：\s]/g, '');
    const items = [];
    for (const el of lab.parentElement.children) {
      if (el === lab) continue;
      for (const t of (el.innerText || '').split('\n')) { const x = t.trim(); if (x && !items.includes(x)) items.push(x); }
    }
    if (label) rows.push({label, items});
  }
  return {res: clean, head: text.slice(0, 6000), verify, loginText: /亲，请登录|登录后查看/.test(text.slice(0, 1600)), coupons: rows};
}
function readDesc() {
  if (window.__tpmDesc) return {source: 'getdesc', text: window.__tpmDesc};
  const urls = [];
  for (const img of document.querySelectorAll('[class*="desc" i] img, [id*="desc" i] img')) {
    const u = img.getAttribute('data-src') || img.getAttribute('src') || '';
    if (/alicdn\.com/.test(u) && !urls.includes(u)) urls.push(u);
  }
  return urls.length ? {source: 'dom', text: urls.join('\n')} : null;
}

/* ---------- 一个商品 ---------- */
async function nicknames() {
  const out = new Set();
  for (const url of ['https://www.taobao.com', 'https://www.tmall.com']) for (const name of NICK_COOKIES) {
    const c = await chrome.cookies.get({url, name}).catch(() => null);
    if (!c || !c.value) continue;
    let v = c.value;
    try { v = decodeURIComponent(v); } catch (e) {}
    try { v = JSON.parse('"' + v.replace(/"/g, '') + '"'); } catch (e) {}  // 张这种写法转回汉字
    if (v) out.add(v);
  }
  return [...out];
}
const exec = async (tabId, func) => (await chrome.scripting.executeScript({target: {tabId}, world: 'MAIN', func}))[0]?.result;
const isLoginHost = url => { try { const h = new URL(url).hostname; return /^(login|passport)\./.test(h); } catch (e) { return false; } };

async function collectOne(win, tabId, row, runId) {
  const t0 = Date.now();
  const base = {run_id: runId, watch_id: row.watch_id, started_at: new Date().toISOString()};
  await chrome.tabs.update(tabId, {url: row.source_url});
  let page = null, loginSince = null;
  // 会话过期时淘宝会先跳登录页再自动登回来，这是浏览器自己的正常流程；停在登录页超过25秒才算要重新登录
  while (Date.now() - t0 < 50e3) {
    await sleep(600);
    const tab = await chrome.tabs.get(tabId);
    if (isLoginHost(tab.url)) {
      loginSince = loginSince || Date.now();
      if (Date.now() - loginSince > 25e3) return {...base, status: 'login_required', login_state: 'not_logged_in'};
      continue;
    }
    if (!/^https:\/\/detail\.tmall\.com\//.test(tab.url || '')) continue;
    page = await exec(tabId, readPage).catch(() => null);
    if (!page) continue;
    if (page.verify) return {...base, status: 'verification_required', login_state: 'unknown'};
    // 切换地址后旧页面还会留一会儿：页面里的商品编号和要采的一致才算新页面到了
    if (page.res && String(page.res.item?.itemId) === String(row.product_id)) break;
    page = null;
  }
  if (!page || !page.res) return {...base, status: 'data_not_found', login_state: 'unknown'};
  // 页头的昵称比商品数据晚出来，最多再等8秒
  const nicks = await nicknames();
  let login = 'unknown';
  for (let i = 0; i < 16; i++) {
    if (nicks.some(n => page.head.slice(0, 1600).includes(n))) { login = 'page_shows_logged_in'; break; }
    if (page.loginText) { login = 'not_logged_in'; break; }
    await sleep(500);
    page = (await exec(tabId, readPage).catch(() => null)) || page;
    if (page.verify) return {...base, status: 'verification_required', login_state: 'unknown'};
  }
  if (login === 'not_logged_in') return {...base, status: 'login_required', login_state: login};
  if (login !== 'page_shows_logged_in') return {...base, status: 'login_unconfirmed', login_state: login};
  // 往下滚动让详情图加载，等详情接口的返回，最多12秒，拿不到就从页面上的图片取
  await exec(tabId, () => window.scrollBy(0, 5000));
  let desc = null;
  for (let i = 0; i < 24 && !(desc && desc.source === 'getdesc'); i++) { await sleep(500); desc = await exec(tabId, readDesc).catch(() => null); }
  await exec(tabId, () => window.scrollTo(0, 0));
  await sleep(800);
  const check = await exec(tabId, readPage).catch(() => null);
  if (check && check.verify) return {...base, status: 'verification_required', login_state: 'unknown'};
  // 优惠行和价格区是陆续加载的，等滚动、详情加载完再读一遍，比刚出商品数据时读得全
  const late = check && check.res && String(check.res.item?.itemId) === String(row.product_id) ? check : page;
  let shot = null;
  try {
    const dataUrl = await chrome.tabs.captureVisibleTab(win, {format: 'jpeg', quality: 72});
    shot = dataUrl.split(',')[1];
  } catch (e) { await log(`${row.watch_id} 首屏截图失败：${e.message}`); }
  return {...base, status: 'ok', login_state: login, res: late.res, body_head: late.head, coupon_rows: late.coupons,
          desc_text: desc ? desc.text : '', desc_source: desc ? desc.source : 'not_seen', screenshot: shot,
          observed_at: new Date().toISOString(), page_seconds: Math.round((Date.now() - t0) / 100) / 10};
}

/* ---------- 一轮 ---------- */
async function runRound({reason, limit = 0}) {
  await recover();
  const {running} = await chrome.storage.local.get('running');
  if (running) { await log('上一轮还没结束，这次不开始'); return; }
  if (!CFG.key) { await log('没有配置密钥（config.local.js），不能上传'); return; }
  await chrome.storage.local.set({running: {beat: Date.now()}});
  // 采集期间不让电脑因为没人操作而睡眠；合盖或电池模式下系统仍可能强制睡眠，要靠接电源、不合盖
  chrome.power.requestKeepAwake('system');
  const runId = utcRunId();
  const products = [];
  let stopped = null, win = null, finished = false;
  try {
    let {rows} = await call('GET', '/api/ingest/watchlist');
    if (limit) rows = rows.slice(0, limit);
    const ids = rows.map(r => r.watch_id);
    const beat = () => chrome.storage.local.set({running: {beat: Date.now(), runId, ids}});
    await beat();
    await log(`开始（${reason}）：${runId}，共${rows.length}个商品`);
    const w = await chrome.windows.create({url: 'about:blank', width: 1440, height: 1000, focused: false});
    win = w.id;
    const tabId = w.tabs[0].id;
    for (const [i, row] of rows.entries()) {
      if (stopped) { products.push({watch_id: row.watch_id, status: 'skipped_batch_stopped'}); continue; }
      let rec;
      try {
        if (i) await sleep(8000 + Math.random() * 7000);  // 商品之间间隔8到15秒
        rec = await collectOne(win, tabId, row, runId);
      } catch (e) {
        if (e instanceof Slept) {
          stopped = 'interrupted';
          products.push({watch_id: row.watch_id, status: 'skipped_batch_stopped'});
          await log(`${row.watch_id} 之前电脑睡着了，这一轮停下，按中断上报`);
          continue;
        }
        rec = {run_id: runId, watch_id: row.watch_id, status: 'error', login_state: 'unknown'};
        await log(`${row.watch_id} 出错：${e.message}`);
      }
      let saved = {status: rec.status};
      try { saved = await call('POST', '/api/ingest/item', rec); }
      catch (e) {
        if (e instanceof Slept) { stopped = 'interrupted'; saved = {status: 'skipped_batch_stopped'}; }
        await log(`${row.watch_id} 上传失败：${e.message}`);
      }
      await beat();
      products.push({watch_id: row.watch_id, status: saved.status});
      await log(`${row.watch_id} ${saved.status}${saved.images_failed ? `（${saved.images_failed}张图没下载成功）` : ''}`);
      if (!stopped && ['login_required', 'verification_required', 'login_unconfirmed'].includes(rec.status)) stopped = rec.status;
    }
    const out = await call('POST', '/api/ingest/finish', {run_id: runId, products, stopped});
    finished = true;
    const ok = products.filter(p => p.status === 'complete' || p.status === 'partial').length;
    await chrome.storage.local.set({last: {runId, at: Date.now(), ok, total: products.length, stopped}});
    await log(`结束：采到${ok}/${products.length}个${stopped ? `，中断原因 ${stopped}` : ''}（服务器已收到 ${out.products} 条）`);
  } catch (e) {
    await log(`这一轮失败：${e.message}`);
  } finally {
    if (win) await chrome.windows.remove(win).catch(() => {});
    chrome.power.releaseKeepAwake();
    // 结束标记没发出去时留着记录，下次由recover()补报中断
    const {running: r} = await chrome.storage.local.get('running');
    if (finished || !(r && r.runId)) await chrome.storage.local.remove('running');
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg && msg.cmd === 'run') { runRound({reason: msg.limit ? `手动试采${msg.limit}个` : '手动采一轮', limit: msg.limit || 0}); reply({started: true}); }
  if (msg && msg.cmd === 'schedule') { schedule().then(() => reply({ok: true})); return true; }
});

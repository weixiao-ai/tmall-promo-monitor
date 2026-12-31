// 天猫竞品采集：在正常打开的Chrome里按时打开商品页，读页面数据和首屏截图，上传到服务器。
// 不控制浏览器、不改页面，登录就是这个Chrome里本人扫码的登录。遇到登录页或验证就停下这一轮，不自己处理。
importScripts('config.local.js', 'shop-top-items.js', 'page-helpers.js');
const CFG = self.TPM_CONFIG || {};
const SLOTS = CFG.slots || [[0, 30], [12, 0], [20, 30]];  // 北京时间；config.local.js可以改
const ACCOUNT_ID = CFG.account_id || 'default_88vip';
const BATCH_SIZE = Math.max(5, Number(CFG.batchSize) || 20);
const BATCH_BREAK_SEC = Math.max(0, Number(CFG.batchBreakSec ?? 180));
const VERSION = chrome.runtime.getManifest().version;
const LATE_LIMIT = 15 * 60e3;                 // 浏览器晚开超过15分钟，这个时段就不补了
const NICK_COOKIES = ['tracknick', 'dnk', 'lgc', '_nk_', 'lid'];
const ITEM_URL_RE = /^https:\/\/(detail\.tmall\.(com|hk)|item\.taobao\.com)\//;
const STALE = 20 * 60e3;

let activeRun = false;
let stopRequested = false;
let lastSigKey = '';

/* ---------- 小工具 ---------- */
// 电脑睡眠时计时器停住，醒来后接着跑。等待比预期多出30秒以上，就当作中途睡过一次，这一轮停下按中断上报，
// 不能把睡醒后读到的半截页面当成登录问题（11-15 12:00和20:30两轮就是这样被误报的）
class Slept extends Error {}
const sleep = async ms => {
  if (ms <= 0) return;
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
    const k = String(CFG.key || '').trim();
    if (!k || k.length % 2 !== 0 || !/^[0-9a-f]+$/i.test(k)) throw new Error('签名密钥未配置或格式无效');
    const raw = new Uint8Array(k.match(/../g).map(h => parseInt(h, 16)));
    hmacKey = await crypto.subtle.importKey('raw', raw, {name: 'HMAC', hash: 'SHA-256'}, false, ['sign']);
  }
  return hmacKey;
}
// 请求签名：时间戳、方法、纯路径（不含查询参数）、请求体哈希，服务器用同一把密钥核对（collector/ingest.py）
async function call(method, path, payload) {
  if (!CFG.server) throw new Error('未配置服务器地址（config.local.js）');
  const signPath = path.split('?')[0];
  const body = payload ? new TextEncoder().encode(JSON.stringify(payload)) : new Uint8Array();
  const bodyHash = hex(await crypto.subtle.digest('SHA-256', body));
  let ts = String(Math.floor(Date.now() / 1000));
  const sigKey = `${ts}|${method}|${signPath}|${bodyHash}`;
  if (sigKey === lastSigKey) {
    await sleep(1050);
    ts = String(Math.floor(Date.now() / 1000));
  }
  lastSigKey = `${ts}|${method}|${signPath}|${bodyHash}`;
  const sig = hex(await crypto.subtle.sign('HMAC', await key(), new TextEncoder().encode(`${ts}\n${method}\n${signPath}\n${bodyHash}`)));
  const t0 = Date.now();
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 45e3);
  let r;
  try {
    r = await fetch(CFG.server + path, {
      method, body: payload ? body : undefined, signal: ctrl.signal,
      headers: {'Content-Type': 'application/json', 'X-Ts': ts, 'X-Sig': sig},
    });
  } catch (e) {
    if (Date.now() - t0 > 60e3) throw new Slept('电脑中途睡眠，上传没发出去');
    throw new Error(e.name === 'AbortError' ? '服务器响应超时（45秒）' : e.message);
  } finally {
    clearTimeout(timer);
  }
  const j = await r.json().catch(() => ({}));
  if (r.status === 403 && j.error === 'stale_request' && Date.now() - t0 > 60e3) throw new Slept('电脑中途睡眠，上传签名已过期');
  if (!r.ok) {
    const err = new Error(`服务器${r.status} ${j.error || ''}`);
    err.status = r.status;
    throw err;
  }
  return j;
}

/* ---------- 定时与崩溃恢复 ---------- */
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
// 上一轮跑到一半Chrome后台被关掉或Service Worker被回收：只对真正开始采商品的轮次补报中断，
// 没拿到清单就失败的不发空批次，并把未采完的商品留给「续采」。
async function recover(force = false) {
  if (activeRun) return;
  const {running} = await chrome.storage.local.get('running');
  if (!running) return;
  const age = Date.now() - (running.beat || running);
  if (!force && age < STALE) return;
  chrome.power.releaseKeepAwake();
  await chrome.alarms.clear('keepalive');
  if (running.runId && (running.queued || (running.ids && running.ids.length))) {
    try {
      const endpoint = running.queued ? '/api/ingest/queue/finish' : '/api/ingest/finish';
      const out = await call('POST', endpoint, {
        run_id: running.runId, stopped: 'interrupted', agent: CFG.agent, account_id: ACCOUNT_ID, version: VERSION,
        products: (running.ids || []).map(w => ({watch_id: w})),
      });
      await log(`${running.runId} 中途停止（电脑睡眠或Chrome后台被回收），已补报中断`);
      const left = out.remaining_rows || running.remaining || [];
      if (left.length) {
        await chrome.storage.local.set({resume: {rows: left, fromRunId: running.runId, reason: 'interrupted', at: Date.now()}});
      }
    } catch (e) { await log(`补报中断失败：${e.message}`); }
  }
  await chrome.storage.local.remove('running');
}
chrome.runtime.onInstalled.addListener(schedule);
chrome.runtime.onStartup.addListener(async () => { await schedule(); await recover(true); });
chrome.alarms.onAlarm.addListener(async a => {
  if (a.name === 'keepalive') {
    if (!activeRun) await recover(true);
    return;
  }
  if (a.name !== 'slot') return;
  const {nextSlot: planned = a.scheduledTime} = await chrome.storage.local.get('nextSlot');
  await schedule();
  await recover();
  if (Date.now() - planned > LATE_LIMIT) { await log(`错过了 ${bjKey(planned)} 这一轮（浏览器当时没开），不补采`); return; }
  const {lastSlot} = await chrome.storage.local.get('lastSlot');
  if (lastSlot === planned) return;
  await chrome.storage.local.set({lastSlot: planned});
  runRound({reason: `定时 ${bjKey(planned)}`});
});

/* ---------- 在商品页里运行的读取函数（整段传进页面执行，不能引用外面的变量） ---------- */
function probePage() {
  const text = document.body ? document.body.innerText || '' : '';
  const VERIFY_RE = /请拖动.*滑块|拖动滑块|滑动验证|请完成.*验证|访问验证|验证失败|请输入验证码|安全验证/;
  const seen = el => {
    if (el.checkVisibility && !el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) return false;
    const r = el.getBoundingClientRect();
    return r.width > 20 && r.height > 10 && r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth;
  };
  const describe = el => {
    const r = el.getBoundingClientRect();
    return `${el.tagName.toLowerCase()}${el.id ? '#' + el.id : ''}${typeof el.className === 'string' && el.className ? '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.') : ''} ${Math.round(r.left)},${Math.round(r.top)} ${Math.round(r.width)}x${Math.round(r.height)}`;
  };
  let verifyWhy = '', hiddenWhy = '';
  if (VERIFY_RE.test(text)) {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n && !verifyWhy; n = walker.nextNode()) {
      if (!/滑块|验证/.test(n.data)) continue;
      let el = n.parentElement, m = null;
      for (let i = 0; i < 3 && el && !(m = (el.textContent || '').match(VERIFY_RE)); i++) el = el.parentElement;
      if (!m) continue;
      if (seen(n.parentElement)) verifyWhy = `页面文字「${m[0]}」在${describe(n.parentElement)}`;
      else hiddenWhy = hiddenWhy || `「${m[0]}」在看不见的${describe(n.parentElement)}`;
    }
  }
  const box = [...document.querySelectorAll('#nocaptcha, .nc-container, iframe[src*="captcha"], iframe[src*="punish"]')].find(seen);
  if (!verifyWhy && box) verifyWhy = `看得见的验证框${box.id ? '#' + box.id : box.tagName.toLowerCase()}${box.src ? ' ' + box.src.split('?')[0] : ''}`;
  const verify = !!verifyWhy;
  const verifyNote = verify ? `${verifyWhy}；页面${location.host}${location.pathname}；标题${document.title.slice(0, 40)}；窗口${innerWidth}x${innerHeight}；另有隐藏的验证文字：${hiddenWhy || '无'}` : '';
  const res = window.__ICE_APP_CONTEXT__?.loaderData?.home?.data?.res || null;
  const head = text.slice(0, 1600);
  const navNick = document.querySelector('#J_SiteNavLogin .site-nav-login-info-nick, .sn-user-nick, a[class*="memberNick"]')?.innerText?.trim() || '';
  return {
    hasRes: !!res, itemId: res?.item?.itemId ? String(res.item.itemId) : '',
    head, navNick, verify, verifyWhy, verifyNote, hiddenWhy,
    loginText: /亲，请登录|登录后查看/.test(head),
  };
}

function extractPage() {
  const text = document.body ? document.body.innerText || '' : '';
  const VERIFY_RE = /请拖动.*滑块|拖动滑块|滑动验证|请完成.*验证|访问验证|验证失败|请输入验证码|安全验证/;
  const seen = el => {
    if (el.checkVisibility && !el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) return false;
    const r = el.getBoundingClientRect();
    return r.width > 20 && r.height > 10 && r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth;
  };
  let verifyWhy = '';
  if (VERIFY_RE.test(text)) {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n && !verifyWhy; n = walker.nextNode()) {
      if (!/滑块|验证/.test(n.data)) continue;
      let el = n.parentElement, m = null;
      for (let i = 0; i < 3 && el && !(m = (el.textContent || '').match(VERIFY_RE)); i++) el = el.parentElement;
      if (m && seen(n.parentElement)) verifyWhy = `页面文字「${m[0]}」`;
    }
  }
  const box = [...document.querySelectorAll('#nocaptcha, .nc-container, iframe[src*="captcha"], iframe[src*="punish"]')].find(seen);
  if (!verifyWhy && box) verifyWhy = `看得见的验证框${box.id ? '#' + box.id : box.tagName.toLowerCase()}`;
  const verify = !!verifyWhy;
  const verifyNote = verify ? `${verifyWhy}；页面${location.host}${location.pathname}；标题${document.title.slice(0, 40)}；窗口${innerWidth}x${innerHeight}` : '';
  const res = window.__ICE_APP_CONTEXT__?.loaderData?.home?.data?.res || null;
  const PRIVATE = new Set(['deliveryvo', 'getaddresslist', 'headatmospherebeltvo']);
  const clean = res ? JSON.parse(JSON.stringify(res, (k, v) => PRIVATE.has(k.toLowerCase()) ? undefined : v)) : null;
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
  const navNick = document.querySelector('#J_SiteNavLogin .site-nav-login-info-nick, .sn-user-nick, a[class*="memberNick"]')?.innerText?.trim() || '';
  return {
    res: clean, adjust: window.__tpmAdjust || null, head: text.slice(0, 6000),
    navNick, verify, verifyWhy, verifyNote, loginText: /亲，请登录|登录后查看/.test(text.slice(0, 1600)), coupons: rows,
  };
}

function readDesc() {
  if (window.__tpmDesc) return {source: 'getdesc', text: window.__tpmDesc, count: 1};
  const urls = [];
  for (const img of document.querySelectorAll('[class*="desc" i] img, [id*="desc" i] img')) {
    const u = img.getAttribute('data-src') || img.getAttribute('src') || '';
    if (/alicdn\.com/.test(u) && !urls.includes(u)) urls.push(u);
  }
  return urls.length ? {source: 'dom', text: urls.join('\n'), count: urls.length} : null;
}

/* ---------- 一个商品 ---------- */
async function nicknames() {
  const out = new Set();
  const urls = ['https://www.taobao.com', 'https://www.tmall.com', 'https://detail.tmall.com', 'https://item.taobao.com'];
  for (const url of urls) for (const name of NICK_COOKIES) {
    const c = await chrome.cookies.get({url, name}).catch(() => null);
    if (!c || !c.value) continue;
    const v = TPMHelpers.decodeCookieNick(c.value);
    if (v) out.add(v);
  }
  return [...out];
}
const exec = async (tabId, func) => (await chrome.scripting.executeScript({target: {tabId}, world: 'MAIN', func}))[0]?.result;
const isLoginHost = url => { try { const h = new URL(url).hostname; return /^(login|passport)\./.test(h); } catch (e) { return false; } };

function checkLoginState(probe, nicks) {
  if (!probe) return 'unknown';
  if (probe.loginText) return 'not_logged_in';
  if (nicks.some(n => probe.head.includes(n))) return 'page_shows_logged_in';
  if (probe.navNick && !/请登录|免费注册/.test(probe.navNick) && nicks.length > 0) return 'page_shows_logged_in';
  return 'unknown';
}

async function collectOne(win, tabId, row, runId) {
  const t0 = Date.now();
  const base = {
    run_id: runId, watch_id: row.watch_id, started_at: new Date().toISOString(),
    agent: CFG.agent, account_id: ACCOUNT_ID, version: VERSION,
  };
  const gate = async p => {
    await log(`${row.watch_id} 判定需要验证：${p.verifyWhy}`);
    let shot = null;
    try {
      await chrome.windows.update(win, {focused: true, state: 'normal'});
      await sleep(1500);
      shot = (await chrome.tabs.captureVisibleTab(win, {format: 'jpeg', quality: 60})).split(',')[1];
    } catch (e) { if (e instanceof Slept) throw e; await log(`${row.watch_id} 验证截图失败：${e.message}`); }
    return {...base, status: 'verification_required', login_state: 'unknown', screenshot: shot, verify_note: p.verifyNote};
  };
  await chrome.tabs.update(tabId, {url: row.source_url});
  let probe = null, loginSince = null, hiddenLogged = false;
  while (Date.now() - t0 < 50e3) {
    await sleep(500);
    const tab = await chrome.tabs.get(tabId);
    if (isLoginHost(tab.url)) {
      loginSince = loginSince || Date.now();
      if (Date.now() - loginSince > 25e3) return {...base, status: 'login_required', login_state: 'not_logged_in'};
      continue;
    }
    if (!ITEM_URL_RE.test(tab.url || '')) continue;
    probe = await exec(tabId, probePage).catch(() => null);
    if (!probe) continue;
    if (probe.verify) return await gate(probe);
    if (probe.hiddenWhy && !hiddenLogged) { hiddenLogged = true; await log(`${row.watch_id} 忽略隐藏的验证文字：${probe.hiddenWhy}`); }
    if (probe.hasRes && probe.itemId === String(row.product_id)) break;
    probe = null;
  }
  if (!probe || !probe.hasRes) return {...base, status: 'data_not_found', login_state: 'unknown'};
  const nicks = await nicknames();
  let login = checkLoginState(probe, nicks);
  for (let i = 0; i < 16 && login === 'unknown'; i++) {
    await sleep(500);
    probe = (await exec(tabId, probePage).catch(() => null)) || probe;
    if (probe.verify) return await gate(probe);
    login = checkLoginState(probe, nicks);
  }
  if (login === 'not_logged_in') return {...base, status: 'login_required', login_state: login};
  if (login !== 'page_shows_logged_in') return {...base, status: 'login_unconfirmed', login_state: login};

  await exec(tabId, () => window.scrollBy(0, 5000));
  let desc = null, stableTicks = 0, lastDomCount = 0;
  for (let i = 0; i < 25; i++) {
    await sleep(400);
    desc = await exec(tabId, readDesc).catch(() => null);
    if (desc && desc.source === 'getdesc') break;
    if (desc && desc.source === 'dom' && desc.count > 0) {
      if (desc.count === lastDomCount) stableTicks++;
      else { lastDomCount = desc.count; stableTicks = 0; }
      if (i >= 5 && stableTicks >= 2) break;
    }
  }
  await exec(tabId, () => window.scrollTo(0, 0));
  await sleep(600);
  const full = await exec(tabId, extractPage).catch(() => null);
  if (!full) return {...base, status: 'data_not_found', login_state: login};
  if (full.verify) return await gate(full);
  if (!full.res || String(full.res.item?.itemId) !== String(row.product_id)) {
    return {...base, status: 'data_not_found', login_state: login};
  }
  const merged = TPMHelpers.mergeAdjustData(full.res, full.adjust);
  if (merged.filledSkus > 0) await log(`${row.watch_id} 由adjust接口补全了${merged.filledSkus}个空价规格`);

  let shot = null;
  for (let attempt = 0; attempt < 2 && !shot; attempt++) {
    try {
      if (attempt) { await chrome.windows.update(win, {focused: true, state: 'normal'}); await sleep(1000); }
      const dataUrl = await chrome.tabs.captureVisibleTab(win, {format: 'jpeg', quality: 72});
      shot = dataUrl.split(',')[1];
    } catch (e) {
      if (e instanceof Slept) throw e;
      await log(`${row.watch_id} 首屏截图失败${attempt ? '（提到前面后重试）' : ''}：${e.message}`);
    }
  }
  return {
    ...base, status: 'ok', login_state: login, res: merged.res, body_head: full.head, coupon_rows: full.coupons,
    desc_text: desc ? desc.text : '', desc_source: desc ? desc.source : 'not_seen', screenshot: shot,
    observed_at: new Date().toISOString(), page_seconds: Math.round((Date.now() - t0) / 100) / 10,
  };
}

/* ---------- 一轮（服务端任务租约队列 + 微批次节奏 + 兼容旧服务端降级） ---------- */
async function runRound({reason, limit = 0, mode = 'scheduled', resumeRows = null}) {
  await recover();
  const {running} = await chrome.storage.local.get('running');
  if (running) { await log('上一轮还没结束，这次不开始'); return; }
  if (!CFG.key) { await log('没有配置密钥（config.local.js），不能上传'); return; }

  activeRun = true;
  stopRequested = false;
  await chrome.storage.local.set({running: {beat: Date.now(), phase: 'init'}});
  await chrome.alarms.create('keepalive', {periodInMinutes: 0.5});
  chrome.power.requestKeepAwake('system');

  let runId = utcRunId();
  const products = [];
  let stopped = null, stoppedAt = null, win = null, finished = false, hasWork = false, usingQueue = false;
  let rows = [];
  try {
    let ids = [];
    const beat = (extra = {}) => chrome.storage.local.set({
      running: {
        beat: Date.now(),
        ...(hasWork ? {runId, queued: usingQueue, ids, remaining: usingQueue ? [] : TPMHelpers.remainingRows(rows, products)} : {}),
        ...extra,
      },
    });

    let tabId, lastTaobaoAt = 0;
    const page = async () => {
      if (!win) {
        const w = await chrome.windows.create({url: 'about:blank', width: 1440, height: 1000, focused: false});
        win = w.id;
        tabId = w.tabs[0].id;
      }
      if (lastTaobaoAt) {
        const targetGap = 8000 + Math.random() * 7000;
        const waitMs = targetGap - (Date.now() - lastTaobaoAt);
        if (waitMs > 0) await sleep(waitMs);
      }
    };

    const microBreak = async (done, total) => {
      if (BATCH_BREAK_SEC <= 0) return;
      await log(`已连续采满${BATCH_SIZE}个，微批次休眠${BATCH_BREAK_SEC}秒以保持平稳节奏`);
      for (let left = BATCH_BREAK_SEC; left > 0 && !stopRequested; left--) {
        if (left === BATCH_BREAK_SEC || left % 5 === 0 || left <= 3) {
          await beat({phase: 'break', done, total, currentId: `微批次休眠 ${left}秒`});
        }
        await sleep(1000);
      }
      lastTaobaoAt = 0;
    };

    // 1. 读锁定店铺销量榜（仅定时/整轮非试采、非续采模式）
    let shops = [];
    if (!limit && !resumeRows && mode === 'scheduled') {
      try { ({shops} = await call('GET', '/api/ingest/shops')); }
      catch (e) { if (e instanceof Slept) throw e; await log(`取要读榜的店铺失败：${e.message}，这一轮只采商品`); }
    }
    for (let si = 0; si < shops.length; si++) {
      if (stopRequested) { stopped = 'interrupted'; stoppedAt = 'shops'; break; }
      const s = shops[si];
      const name = `${s.url}${s.keyword ? `（${s.keyword}）` : ''}`;
      await beat({phase: 'shops', done: si, total: shops.length, currentId: name});
      try {
        await page();
        const r = await readShopList(tabId, TPMShop.salesUrl(s.url, s.keyword));
        lastTaobaoAt = Date.now();
        if (r.status === 'login_required' || r.status === 'verification_required') {
          stopped = r.status; stoppedAt = 'shops'; hasWork = true;
          await log(`读榜 ${name}：${r.status}，这一轮停下`); break;
        }
        if (r.status === 'timeout') { await log(`读榜 ${name}：30秒没等到列表，下一轮再读`); continue; }
        const out = await call('POST', '/api/ingest/ranking', {key: s.key, agent: CFG.agent, account_id: ACCOUNT_ID, version: VERSION, ...r});
        await log(`读榜 ${name}：${r.status}${r.items ? `，前${r.items.length}名，新进${out.new}个` : ''}${out.changed ? `，列表异动${out.changed}个` : ''}${out.skipped ? `，跳过${out.skipped}个` : ''}`);
      } catch (e) {
        if (!(e instanceof Slept)) { await log(`读榜 ${name} 出错：${e.message}，跳过这家店`); continue; }
        stopped = 'interrupted'; stoppedAt = 'shops'; hasWork = true;
        await log('读榜时电脑睡着了，这一轮停下，按中断上报');
        break;
      } finally { await beat(); }
    }

    // 2. 优先走服务端任务租约队列（支持无活动期试采、分层排序、多机协同）；若旧服务端返回404则平滑降级
    let queueMeta = null;
    if (!stopped && !resumeRows) {
      try {
        queueMeta = await call('POST', '/api/ingest/queue/start', {
          mode, limit, agent: CFG.agent, account_id: ACCOUNT_ID, version: VERSION,
        });
        usingQueue = true;
      } catch (e) {
        if (e.status !== 404) throw e;
      }
    }

    if (usingQueue && !stopped) {
      if (!queueMeta.run_id || !queueMeta.total) {
        finished = true;
        await log(`（${reason}）服务器返回 0 个待采商品${mode === 'probe' ? '（请先在网页添加至少一个商品）' : '：当前无覆盖今天的监测活动，可点「试采1个商品」或到网页新建活动'}`);
        return;
      }
      runId = queueMeta.run_id;
      hasWork = true;
      const total = queueMeta.total;
      let doneCount = queueMeta.done || 0, sinceBreak = 0;
      const hint = queueMeta.source_reason === 'probe_fallback' ? '，无活动排期兜底试采' : (queueMeta.joined ? '，协同续领队列' : '');
      await beat({phase: 'items', done: doneCount, total, currentId: ''});
      await log(`开始（${reason}${hint}）：${runId}，共${total}个商品`);

      while (!stopped) {
        if (stopRequested) {
          stopped = 'interrupted';
          await log('已按手动指令停止本轮，未采商品已保留供续采');
          break;
        }
        const claimed = await call('POST', '/api/ingest/queue/claim', {
          run_id: runId, agent: CFG.agent, account_id: ACCOUNT_ID, version: VERSION, count: 1,
        });
        if (claimed.closed || !claimed.tasks.length) break;
        const row = claimed.tasks[0];
        const tierTag = row.tier && row.tier !== 'core' ? `[${row.tier}]` : '';
        await beat({phase: 'items', done: claimed.done, total: claimed.total, currentId: `${row.watch_id}${tierTag}`});
        let rec;
        try {
          await page();
          rec = await collectOne(win, tabId, row, runId);
          lastTaobaoAt = Date.now();
        } catch (e) {
          if (e instanceof Slept) {
            stopped = 'interrupted';
            await log(`${row.watch_id} 之前电脑睡着了，这一轮停下，按中断上报`);
            break;
          }
          rec = {run_id: runId, watch_id: row.watch_id, status: 'error', login_state: 'unknown', agent: CFG.agent, account_id: ACCOUNT_ID};
          await log(`${row.watch_id} 出错：${e.message}`);
        }
        let saved = {status: rec.status};
        try { saved = await call('POST', '/api/ingest/item', rec); }
        catch (e) {
          if (e instanceof Slept) { stopped = 'interrupted'; }
          await log(`${row.watch_id} 上传失败：${e.message}`);
        }
        products.push({watch_id: row.watch_id, status: saved.status});
        doneCount = claimed.done + 1;
        sinceBreak++;
        await beat({phase: 'items', done: doneCount, total: claimed.total, currentId: row.watch_id});
        const statusMsg = saved.status === 'archiving' ? `已上传（后台归档${saved.queued_images || 0}张图）` : saved.status;
        await log(`${row.watch_id}${tierTag} ${statusMsg}${saved.images_failed ? `（${saved.images_failed}张图失败）` : ''}`);
        if (!stopped && ['login_required', 'verification_required', 'login_unconfirmed'].includes(rec.status)) {
          stopped = rec.status;
          break;
        }
        if (!stopped && sinceBreak >= BATCH_SIZE && claimed.pending > 0) {
          sinceBreak = 0;
          await microBreak(doneCount, claimed.total);
        }
      }

      const out = await call('POST', '/api/ingest/queue/finish', {
        run_id: runId, stopped, stopped_at: stoppedAt, agent: CFG.agent, account_id: ACCOUNT_ID, version: VERSION,
      });
      finished = true;
      const ok = products.filter(p => ['complete', 'partial', 'archiving'].includes(p.status)).length;
      const left = out.remaining_rows || [];
      if (left.length && stopped) {
        await chrome.storage.local.set({resume: {rows: left, fromRunId: runId, reason: stopped, at: Date.now()}});
      } else if (!left.length) {
        await chrome.storage.local.remove('resume');
      }
      await chrome.storage.local.set({last: {runId, at: Date.now(), ok, total: out.products || total, stopped}});
      await log(`结束：本机采完${ok}个，批次共${out.products}条${stopped ? `，中断原因 ${stopped}` : ''}（服务端原图归档已完成）`);
      return;
    }

    // 3. 降级路径（续采剩余清单 或 旧版服务端）
    if (!stopped) {
      if (resumeRows) rows = resumeRows;
      else ({rows} = await call('GET', mode === 'probe' ? `/api/ingest/probe?limit=${limit || 1}` : '/api/ingest/watchlist'));
    }
    if (limit && !resumeRows) rows = rows.slice(0, limit);
    if (!rows.length && !stopped) {
      finished = true;
      await log(`（${reason}）服务器返回 0 个待采商品：当前日期不在任何监测活动窗口内`);
      return;
    }

    hasWork = true;
    ids = rows.map(r => r.watch_id);
    await beat({phase: 'items', done: 0, total: rows.length, currentId: ids[0] || ''});
    await log(`开始（${reason}）：${runId}，共${rows.length}个商品`);

    let sinceBreak = 0;
    for (let i = 0; i < rows.length; i++) {
      const row = rows[i];
      if (stopRequested && !stopped) {
        stopped = 'interrupted';
        await log('已按手动指令停止本轮，未采商品已保留供续采');
      }
      if (stopped) { products.push({watch_id: row.watch_id, status: 'skipped_batch_stopped'}); continue; }
      await beat({phase: 'items', done: i, total: rows.length, currentId: row.watch_id});
      let rec;
      try {
        await page();
        rec = await collectOne(win, tabId, row, runId);
        lastTaobaoAt = Date.now();
      } catch (e) {
        if (e instanceof Slept) {
          stopped = 'interrupted';
          products.push({watch_id: row.watch_id, status: 'skipped_batch_stopped'});
          await log(`${row.watch_id} 之前电脑睡着了，这一轮停下，按中断上报`);
          continue;
        }
        rec = {run_id: runId, watch_id: row.watch_id, status: 'error', login_state: 'unknown', agent: CFG.agent, account_id: ACCOUNT_ID};
        await log(`${row.watch_id} 出错：${e.message}`);
      }
      let saved = {status: rec.status};
      try { saved = await call('POST', '/api/ingest/item', rec); }
      catch (e) {
        if (e instanceof Slept) { stopped = 'interrupted'; saved = {status: 'skipped_batch_stopped'}; }
        await log(`${row.watch_id} 上传失败：${e.message}`);
      }
      products.push({watch_id: row.watch_id, status: saved.status});
      sinceBreak++;
      await beat({phase: 'items', done: i + 1, total: rows.length, currentId: row.watch_id});
      const statusMsg = saved.status === 'archiving' ? `已上传（后台归档${saved.queued_images || 0}张图）` : saved.status;
      await log(`${row.watch_id} ${statusMsg}${saved.images_failed ? `（${saved.images_failed}张图失败）` : ''}`);
      if (!stopped && ['login_required', 'verification_required', 'login_unconfirmed'].includes(rec.status)) stopped = rec.status;
      if (!stopped && sinceBreak >= BATCH_SIZE && i + 1 < rows.length) {
        sinceBreak = 0;
        await microBreak(i + 1, rows.length);
      }
    }

    const out = await call('POST', '/api/ingest/finish', {
      run_id: runId, products, stopped, stopped_at: stoppedAt, agent: CFG.agent, account_id: ACCOUNT_ID, version: VERSION,
    });
    finished = true;
    const ok = products.filter(p => ['complete', 'partial', 'archiving'].includes(p.status)).length;
    const left = TPMHelpers.remainingRows(rows, products);
    if (left.length && stopped) {
      await chrome.storage.local.set({resume: {rows: left, fromRunId: runId, reason: stopped, at: Date.now()}});
    } else if (!left.length) {
      await chrome.storage.local.remove('resume');
    }
    await chrome.storage.local.set({last: {runId, at: Date.now(), ok, total: products.length, stopped}});
    await log(`结束：采到${ok}/${products.length}个${stopped ? `，中断原因 ${stopped}` : ''}（服务器已收到 ${out.products} 条）`);
  } catch (e) {
    await log(`这一轮失败：${e.message}`);
  } finally {
    activeRun = false;
    stopRequested = false;
    await chrome.alarms.clear('keepalive');
    if (win && stopped === 'verification_required') {
      await chrome.windows.update(win, {focused: true, state: 'normal'}).catch(() => {});
      await log('采集窗口留着没关：请看窗口里有没有滑块，有就自己拖过去，再点「继续上次未完成」续采');
    } else if (win) await chrome.windows.remove(win).catch(() => {});
    chrome.power.releaseKeepAwake();
    if (finished || !hasWork) await chrome.storage.local.remove('running');
  }
}

/* ---------- 诊断与单页即时检测（不依赖活动窗口） ---------- */
async function checkStatus() {
  const nicks = await nicknames();
  const diag = {at: Date.now(), ok: false, nicksCount: nicks.length, shops: 0, due: 0, active: 0, agent: CFG.agent || '', account: ACCOUNT_ID, error: ''};
  try {
    const [{shops = []}, wl] = await Promise.all([
      call('GET', '/api/ingest/shops'),
      call('GET', '/api/ingest/watchlist'),
    ]);
    diag.ok = true;
    diag.shops = shops.length;
    diag.due = (wl.rows || []).length;
    diag.active = wl.active_count ?? diag.due;
  } catch (e) {
    diag.error = e.message;
  }
  await chrome.storage.local.set({diag});
  return diag;
}

async function inspectCurrentTab() {
  const save = r => chrome.storage.local.set({inspectResult: {...r, at: Date.now()}});
  const [tab] = await chrome.tabs.query({active: true, lastFocusedWindow: true});
  if (!tab || !ITEM_URL_RE.test(tab.url || '')) {
    return save({status: 'not_item_page', message: '请先切到一个天猫或淘宝商品详情页再检测'});
  }
  const full = await exec(tab.id, extractPage).catch(e => ({error: e.message}));
  if (!full || full.error) return save({status: 'error', message: full?.error || '读取页面失败'});
  if (full.verify) return save({status: 'verification_required', message: `页面出现可见验证：${full.verifyWhy}`});
  if (!full.res) return save({status: 'no_data', message: '未找到首屏数据 __ICE_APP_CONTEXT__，请确认页面已加载完并刷新一次'});
  const merged = TPMHelpers.mergeAdjustData(full.res, full.adjust);
  const res = merged.res;
  const nicks = await nicknames();
  const login = checkLoginState(full, nicks);
  const desc = await exec(tab.id, readDesc).catch(() => null);
  const skus = (res.skuBase?.skus || []);
  const info = (res.skuCore?.sku2info || {});
  let priced = 0, minFen = Infinity, maxFen = 0;
  for (const s of skus) {
    const row = info[String(s.skuId)] || {};
    const f = Number(row.subPrice?.priceMoney ?? row.price?.priceMoney ?? NaN);
    if (Number.isFinite(f) && f >= 0) { priced++; if (f < minFen) minFen = f; if (f > maxFen) maxFen = f; }
  }
  return save({
    status: 'ok',
    itemId: String(res.item?.itemId || ''),
    title: res.componentsVO?.titleVO?.title?.title || tab.title || '',
    shopName: res.seller?.shopName || '',
    login,
    totalSkus: skus.length,
    pricedSkus: priced,
    emptySkus: skus.length - priced,
    filledByAdjust: merged.filledSkus,
    minYuan: minFen < Infinity ? minFen / 100 : null,
    maxYuan: maxFen > 0 ? maxFen / 100 : null,
    couponsCount: (full.coupons || []).reduce((a, r) => a + r.items.length, 0),
    descSource: desc ? desc.source : 'not_seen',
    hasAdjust: !!full.adjust,
  });
}

async function stopOrReset() {
  if (activeRun) {
    stopRequested = true;
    await log('已请求停止当前轮次，等待当前商品完成');
    return {stopping: true};
  }
  await chrome.alarms.clear('keepalive');
  chrome.power.releaseKeepAwake();
  await chrome.storage.local.remove('running');
  await log('已清除卡住的运行状态');
  return {reset: true};
}

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (!msg) return;
  if (msg.cmd === 'shop-read') { readShopRanking(msg.url, msg.keyword); reply({started: true}); }
  if (msg.cmd === 'run') {
    const probe = !!msg.limit;
    runRound({reason: probe ? `手动试采${msg.limit}个` : '手动采一轮', limit: msg.limit || 0, mode: probe ? 'probe' : 'scheduled'});
    reply({started: true});
  }
  if (msg.cmd === 'resume') {
    chrome.storage.local.get('resume').then(({resume}) => {
      if (resume?.rows?.length) runRound({reason: `续采剩余${resume.rows.length}个`, resumeRows: resume.rows});
      reply({started: !!resume?.rows?.length});
    });
    return true;
  }
  if (msg.cmd === 'clear-resume') { chrome.storage.local.remove('resume').then(() => reply({ok: true})); return true; }
  if (msg.cmd === 'stop') { stopOrReset().then(reply); return true; }
  if (msg.cmd === 'check-status') { checkStatus().then(reply); return true; }
  if (msg.cmd === 'inspect-current') { inspectCurrentTab().then(() => reply({ok: true})); return true; }
  if (msg.cmd === 'schedule') { schedule().then(() => reply({ok: true})); return true; }
});

/* ---------- 试读店铺销量榜（工单03）：手动触发，结果只在面板里显示，不上传 ---------- */
const nearSlot = now => SLOTS.some(([h, m]) => {
  const d = Math.abs((now / 60e3 + 480) % 1440 - (h * 60 + m));
  return Math.min(d, 1440 - d) <= 30;
});
async function readShopRanking(input, keyword) {
  const save = shopResult => chrome.storage.local.set({shopResult: {...shopResult, at: Date.now()}});
  const {running, shopResult} = await chrome.storage.local.get(['running', 'shopResult']);
  if (shopResult?.status === 'reading' && Date.now() - shopResult.at < 60e3) return;
  if (running && Date.now() - (running.beat || running) < STALE) return save({status: 'collection_running'});
  if (nearSlot(Date.now())) return save({status: 'near_slot'});
  let url;
  try { url = TPMShop.salesUrl(input, keyword); } catch (e) { return save({status: 'bad_url'}); }
  await save({status: 'reading'});
  const tab = await chrome.tabs.create({url, active: true});
  await save(await readShopList(tab.id, url, false).catch(() => ({status: 'read_failed'})));
}

async function readShopList(tabId, url, navigate = true) {
  if (navigate) {
    await exec(tabId, () => { window.__tpmShopList = null; }).catch(() => {});
    await chrome.tabs.update(tabId, {url});
  }
  const t0 = Date.now();
  while (Date.now() - t0 < 30e3) {
    await sleep(500);
    const {url: landed} = await chrome.tabs.get(tabId);
    if (isLoginHost(landed)) return {status: 'login_required'};
    const page = await exec(tabId, probePage).catch(() => null);
    if (page?.verify) return {status: 'verification_required'};
    const list = await exec(tabId, () => window.__tpmShopList).catch(() => null);
    if (list && new URL(list.page).host === new URL(landed).host) return TPMShop.checkList(list, url, landed);
  }
  return {status: 'timeout'};
}

// 天猫竞品采集：在正常打开的Chrome里按时打开商品页，读页面数据和首屏截图，上传到服务器。
// 不控制浏览器、不改页面，登录就是这个Chrome里本人扫码的登录。遇到登录页或验证就停下这一轮，不自己处理。
importScripts('config.local.js');
importScripts('shop-top-items.js');
const CFG = self.TPM_CONFIG || {};
const SLOTS = CFG.slots || [[0, 30], [12, 0], [20, 30]];  // 北京时间；config.local.js可以改，服务器那台错开15分钟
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
  // 请求发出后电脑睡着，醒来才送到服务器，签名已经过期；服务器超时或500不当成睡眠
  if (r.status === 403 && j.error === 'stale_request' && Date.now() - t0 > 60e3) throw new Slept('电脑中途睡眠，上传签名已过期');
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
      await call('POST', '/api/ingest/finish', {run_id: running.runId, stopped: 'interrupted', agent: CFG.agent,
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
  // 只认看得见的验证。淘宝商品页里预先埋着隐藏的滑块和它的文字（11-20下午起，Mac和服务器上
  // 页面正常打开也被判成需要验证），innerText会把透明、移出屏幕的文字也算进去，所以要逐个看元素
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
      // 文字可能拆在相邻几个标签里，往上找三层凑齐整句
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
  // 判定依据连同页面地址、窗口大小一起留底，真滑块页地址和标题通常跟商品页不一样
  const verifyNote = verify ? `${verifyWhy}；页面${location.host}${location.pathname}；标题${document.title.slice(0, 40)}；窗口${innerWidth}x${innerHeight}；另有隐藏的验证文字：${hiddenWhy || '无'}` : '';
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
  return {res: clean, head: text.slice(0, 6000), verify, verifyWhy, verifyNote, hiddenWhy, loginText: /亲，请登录|登录后查看/.test(text.slice(0, 1600)), coupons: rows};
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
  // 判成需要验证：把窗口提到前面截一张当时的样子，连同判定依据一起上传，事后核对是真滑块还是误判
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
  let page = null, loginSince = null, hiddenLogged = false;
  // 会话过期时淘宝会先跳登录页再自动登回来，这是浏览器自己的正常流程；停在登录页超过25秒才算要重新登录
  while (Date.now() - t0 < 50e3) {
    await sleep(600);
    const tab = await chrome.tabs.get(tabId);
    if (isLoginHost(tab.url)) {
      loginSince = loginSince || Date.now();
      if (Date.now() - loginSince > 25e3) return {...base, status: 'login_required', login_state: 'not_logged_in'};
      continue;
    }
    if (!/^https:\/\/(detail\.tmall|item\.taobao)\.com\//.test(tab.url || '')) continue;
    page = await exec(tabId, readPage).catch(() => null);
    if (!page) continue;
    if (page.verify) return await gate(page);
    if (page.hiddenWhy && !hiddenLogged) { hiddenLogged = true; await log(`${row.watch_id} 忽略隐藏的验证文字：${page.hiddenWhy}`); }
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
    if (page.verify) return await gate(page);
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
  if (check && check.verify) return await gate(check);
  // 优惠行和价格区是陆续加载的，等滚动、详情加载完再读一遍，比刚出商品数据时读得全
  const late = check && check.res && String(check.res.item?.itemId) === String(row.product_id) ? check : page;
  // 采集窗口被别的窗口完全盖住时，Chrome不再画这个窗口，截图报image readback failed（11-16 20:30那轮）。
  // 失败一次就把采集窗口提到最前面再截，只在被盖住时打扰一下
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
    let ids = [];
    const beat = () => chrome.storage.local.set({running: {beat: Date.now(), runId, ids}});
    await beat();
    let tabId, opened = 0;
    const page = async () => {  // 第一次用时才弹采集窗口；页面之间间隔8到15秒
      if (!win) {
        const w = await chrome.windows.create({url: 'about:blank', width: 1440, height: 1000, focused: false});
        win = w.id;
        tabId = w.tabs[0].id;
      }
      if (opened++) await sleep(8000 + Math.random() * 7000);
    };
    // 先读监测活动锁定的店铺销量榜（每家店每天一次），进榜的商品服务器会加进这一轮的清单。
    // 一家店读不出来或上传被拒只跳过这家店，下一轮再读；只有登录、滑块、电脑睡眠才停整轮
    let shops = [], stoppedAt = null;
    if (!limit) {
      try { ({shops} = await call('GET', '/api/ingest/shops')); }
      catch (e) { if (e instanceof Slept) throw e; await log(`取要读榜的店铺失败：${e.message}，这一轮只采商品`); }
    }
    for (const s of shops) {
      const name = `${s.url}${s.keyword ? `（${s.keyword}）` : ''}`;
      try {
        await page();
        const r = await readShopList(tabId, TPMShop.salesUrl(s.url, s.keyword));
        if (r.status === 'login_required' || r.status === 'verification_required') {
          stopped = r.status; stoppedAt = 'shops'; await log(`读榜 ${name}：${r.status}，这一轮停下`); break;
        }
        if (r.status === 'timeout') { await log(`读榜 ${name}：30秒没等到列表，下一轮再读`); continue; }
        const out = await call('POST', '/api/ingest/ranking', {key: s.key, ...r});
        await log(`读榜 ${name}：${r.status}${r.items ? `，前${r.items.length}名，新进${out.new}个` : ''}${out.skipped ? `，${out.skipped}个链接采不了已跳过` : ''}`);
      } catch (e) {
        if (!(e instanceof Slept)) { await log(`读榜 ${name} 出错：${e.message}，跳过这家店`); continue; }
        stopped = 'interrupted';
        await log('读榜时电脑睡着了，这一轮停下，按中断上报');
        break;
      } finally { await beat(); }
    }
    let rows = [];
    if (!stopped) ({rows} = await call('GET', '/api/ingest/watchlist'));
    if (limit) rows = rows.slice(0, limit);
    if (!rows.length && !stopped) { finished = true; await log(`（${reason}）这一轮没有要采的商品`); return; }
    ids = rows.map(r => r.watch_id);
    await beat();
    await log(`开始（${reason}）：${runId}，共${rows.length}个商品`);
    for (const row of rows) {
      if (stopped) { products.push({watch_id: row.watch_id, status: 'skipped_batch_stopped'}); continue; }
      let rec;
      try {
        await page();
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
    const out = await call('POST', '/api/ingest/finish', {run_id: runId, products, stopped, stopped_at: stoppedAt, agent: CFG.agent});
    finished = true;
    const ok = products.filter(p => p.status === 'complete' || p.status === 'partial').length;
    await chrome.storage.local.set({last: {runId, at: Date.now(), ok, total: products.length, stopped}});
    await log(`结束：采到${ok}/${products.length}个${stopped ? `，中断原因 ${stopped}` : ''}（服务器已收到 ${out.products} 条）`);
  } catch (e) {
    await log(`这一轮失败：${e.message}`);
  } finally {
    // 判成需要验证时窗口留着、提到前面，让本人亲眼看有没有滑块，有就自己拖；扩展不碰它
    if (win && stopped === 'verification_required') {
      await chrome.windows.update(win, {focused: true, state: 'normal'}).catch(() => {});
      await log('采集窗口留着没关：请看窗口里有没有滑块，有就自己拖过去，再点「现在采一轮」补采');
    } else if (win) await chrome.windows.remove(win).catch(() => {});
    chrome.power.releaseKeepAwake();
    // 结束标记没发出去时留着记录，下次由recover()补报中断
    const {running: r} = await chrome.storage.local.get('running');
    if (finished || !(r && r.runId)) await chrome.storage.local.remove('running');
  }
}

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg && msg.cmd === 'shop-read') { readShopRanking(msg.url, msg.keyword); reply({started: true}); }
  if (msg && msg.cmd === 'run') { runRound({reason: msg.limit ? `手动试采${msg.limit}个` : '手动采一轮', limit: msg.limit || 0}); reply({started: true}); }
  if (msg && msg.cmd === 'schedule') { schedule().then(() => reply({ok: true})); return true; }
});

/* ---------- 试读店铺销量榜（工单03）：手动触发，结果只在面板里显示，不上传 ---------- */
// 离定时采集30分钟以内不读，免得同一账号同时开两批淘宝页面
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
  // 打开的页面留着，方便本人对照，遇到登录或滑块也由本人处理
  const tab = await chrome.tabs.create({url, active: true});
  // 本人中途关掉页面等情况会出错，要回写结果，不然面板一直显示正在读
  await save(await readShopList(tab.id, url, false).catch(() => ({status: 'read_failed'})));
}

// 在标签页里打开店铺销量页，等hook.js截到列表。定时采集和试读共用
async function readShopList(tabId, url, navigate = true) {
  if (navigate) {
    // 同一个标签页换地址时旧页面还会留一会儿，先清掉旧页面上截到的列表，免得读成上一家店的
    await exec(tabId, () => { window.__tpmShopList = null; }).catch(() => {});
    await chrome.tabs.update(tabId, {url});
  }
  const t0 = Date.now();
  while (Date.now() - t0 < 30e3) {
    await sleep(500);
    const {url: landed} = await chrome.tabs.get(tabId);
    if (isLoginHost(landed)) return {status: 'login_required'};
    const page = await exec(tabId, readPage).catch(() => null);
    if (page?.verify) return {status: 'verification_required'};
    const list = await exec(tabId, () => window.__tpmShopList).catch(() => null);
    // 换店时上一家店的旧页面可能还在、还晚到一份列表；列表所在页面和标签页当前域名一致才算这家店的
    if (list && new URL(list.page).host === new URL(landed).host) return TPMShop.checkList(list, url, landed);
  }
  return {status: 'timeout'};
}

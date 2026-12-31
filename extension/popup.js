const bj = t => new Date(t + 8 * 3600e3).toISOString().slice(5, 16).replace('T', ' ');

async function render() {
  const s = await chrome.storage.local.get(['nextSlot', 'last', 'logs', 'running', 'shopResult', 'resume', 'diag', 'inspectResult']);
  document.getElementById('next').textContent = s.nextSlot ? `${bj(s.nextSlot)}（北京时间）` : '还没排上';
  document.getElementById('last').textContent = s.last ? `${bj(s.last.at)} 采到${s.last.ok}/${s.last.total}个${s.last.stopped ? '，中断：' + s.last.stopped : ''}` : '还没有';

  const busy = s.running && Date.now() - (s.running.beat || s.running) < 20 * 60e3;
  const stateRow = document.getElementById('state-row');
  stateRow.classList.toggle('hidden', !busy);
  if (busy) {
    const r = s.running;
    const phaseLabel = r.phase === 'shops' ? '读榜' : r.phase === 'break' ? '微批次休眠' : '采商品';
    const progress = r.total ? `${phaseLabel} ${r.done || 0}/${r.total}${r.currentId ? ' · ' + r.currentId : ''}` : '正在初始化，请不要关闭弹出窗口';
    document.getElementById('state').textContent = progress;
  }
  for (const id of ['try1', 'all', 'shop-read', 'resume']) document.getElementById(id).disabled = !!busy;

  const diagEl = document.getElementById('diag');
  if (s.diag) {
    if (!s.diag.ok) {
      diagEl.textContent = `${bj(s.diag.at)} 服务器检查失败：${s.diag.error}`;
    } else if (s.diag.due === 0 && s.diag.shops === 0) {
      diagEl.textContent = `${bj(s.diag.at)} 服务器正常 · 节点:${s.diag.agent || '—'} · 淘宝Cookie:${s.diag.nicksCount ? '已登录' : '未发现'} · 活动待采 0（已登记 ${s.diag.active || 0} 个，可直接点「试采1个商品」）`;
    } else {
      diagEl.textContent = `${bj(s.diag.at)} 服务器正常 · 节点:${s.diag.agent || '—'} · 淘宝Cookie:${s.diag.nicksCount ? '已登录' : '未发现'} · 待读店 ${s.diag.shops} 家，待采商品 ${s.diag.due} 个`;
    }
  }

  const resumeBox = document.getElementById('resume-box');
  if (s.resume?.rows?.length) {
    resumeBox.classList.remove('hidden');
    document.getElementById('resume-text').textContent = `上次中断（${s.resume.reason}）还有 ${s.resume.rows.length} 个商品未采，处理完验证/登录后可直接续采`;
  } else {
    resumeBox.classList.add('hidden');
  }

  if (s.inspectResult) showInspectResult(s.inspectResult);
  if (s.shopResult) showShopResult(s.shopResult);
  document.getElementById('logs').textContent = (s.logs || []).slice(0, 30).join('\n') || '—';
}

function showInspectResult(r) {
  const el = document.getElementById('inspect-result');
  el.classList.remove('k');
  if (r.status !== 'ok') {
    el.textContent = `${bj(r.at)} ${r.message || r.status}`;
    return;
  }
  const price = r.minYuan != null ? (r.minYuan === r.maxYuan ? `¥${r.minYuan}` : `¥${r.minYuan} ~ ¥${r.maxYuan}`) : '无';
  const lines = [
    `${bj(r.at)} 提取成功（${r.login === 'page_shows_logged_in' ? '已确认登录' : r.login}）`,
    `商品：${r.title.slice(0, 36)}（ID ${r.itemId}）`,
    `店铺：${r.shopName || '—'}`,
    `规格：有价 ${r.pricedSkus}/${r.totalSkus}${r.emptySkus ? `（空价 ${r.emptySkus}）` : ''}${r.filledByAdjust ? `（adjust补全 ${r.filledByAdjust}）` : ''}`,
    `价格范围：${price} · 页面优惠 ${r.couponsCount} 条`,
    `详情图来源：${r.descSource} · adjust捕获：${r.hasAdjust ? '是' : '否'}`,
  ];
  el.textContent = lines.join('\n');
}

const shopStatus = {
  reading: '正在读，打开的页面不要关。', ok: '销量前10名如下，可以和打开的页面对照。',
  empty: '店内搜索没有结果。', unknown_layout: '列表结构认不出来，淘宝可能改了页面，没有读出排名。',
  shop_mismatch: '列表里的店铺编号和输入的店铺对不上（编号为空就是没读到）。', keyword_lost: '跳转后搜索词丢了，读到的不是这个词的榜单。',
  login_required: '跳到了登录页，在打开的页面里登录后再试。', verification_required: '出现滑块或验证，在打开的页面里本人处理后再试。',
  collection_running: '正在定时采集，等采完再试。', near_slot: '离定时采集不到30分钟，过了再试。',
  bad_url: '请填天猫或淘宝店铺首页链接。', timeout: '30秒内没等到销量列表。',
  read_failed: '页面被关掉或读取出错，没读出来。',
};
function showShopResult(r) {
  const lines = [`${bj(r.at)} ${shopStatus[r.status]}`];
  if (r.status === 'ok' || r.status === 'shop_mismatch') lines.push(`列表里的店铺编号：${r.shopId || '空'}，卖家编号：${r.sellerId || '空'}`);
  for (const item of r.items || []) lines.push(`${item.rank}. ${item.title}\n编号${item.itemId} ¥${item.priceText}\n${item.sourceUrl}`);
  document.getElementById('shop-result').textContent = lines.join('\n');
}

document.getElementById('refresh').onclick = () => chrome.runtime.sendMessage({cmd: 'check-status'}).then(render);
document.getElementById('stop').onclick = () => chrome.runtime.sendMessage({cmd: 'stop'}).then(render);
document.getElementById('resume').onclick = () => chrome.runtime.sendMessage({cmd: 'resume'}).then(render);
document.getElementById('clear-resume').onclick = () => chrome.runtime.sendMessage({cmd: 'clear-resume'}).then(render);
document.getElementById('inspect').onclick = () => chrome.runtime.sendMessage({cmd: 'inspect-current'}).then(render);
document.getElementById('shop-read').onclick = () => chrome.runtime.sendMessage({
  cmd: 'shop-read',
  url: document.getElementById('shop-url').value.trim(),
  keyword: document.getElementById('shop-keyword').value,
}).then(render);
document.getElementById('try1').onclick = () => chrome.runtime.sendMessage({cmd: 'run', limit: 1}).then(render);
document.getElementById('all').onclick = () => {
  if (confirm('现在按清单采一轮？会弹出一个窗口依次打开全部商品。')) chrome.runtime.sendMessage({cmd: 'run'}).then(render);
};
chrome.runtime.sendMessage({cmd: 'schedule'}).catch(() => {});
render();
setInterval(render, 2000);

const bj = t => new Date(t + 8 * 3600e3).toISOString().slice(5, 16).replace('T', ' ');
async function render() {
  const s = await chrome.storage.local.get(['nextSlot', 'last', 'logs', 'running', 'shopResult']);
  document.getElementById('next').textContent = s.nextSlot ? `${bj(s.nextSlot)}（北京时间）` : '还没排上';
  document.getElementById('last').textContent = s.last ? `${bj(s.last.at)} 采到${s.last.ok}/${s.last.total}个${s.last.stopped ? '，中断：' + s.last.stopped : ''}` : '还没有';
  const busy = s.running && Date.now() - (s.running.beat || s.running) < 20 * 60e3;
  document.getElementById('state').textContent = busy ? '正在采集，请不要关闭弹出的窗口' : '';
  for (const id of ['try1', 'all', 'shop-read']) document.getElementById(id).disabled = !!busy;
  if (s.shopResult) showShopResult(s.shopResult);
  document.getElementById('logs').textContent = (s.logs || []).slice(0, 30).join('\n') || '—';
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
document.getElementById('shop-read').onclick = () => chrome.runtime.sendMessage({cmd: 'shop-read',
  url: document.getElementById('shop-url').value.trim(), keyword: document.getElementById('shop-keyword').value}).then(render);
document.getElementById('try1').onclick = () => chrome.runtime.sendMessage({cmd: 'run', limit: 1}).then(render);
document.getElementById('all').onclick = () => {
  if (confirm('现在按清单采一轮？会弹出一个窗口依次打开全部商品，大约5分钟。')) chrome.runtime.sendMessage({cmd: 'run'}).then(render);
};
chrome.runtime.sendMessage({cmd: 'schedule'}).catch(() => {});
render();
setInterval(render, 2000);

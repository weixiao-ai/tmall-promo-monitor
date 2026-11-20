const bj = t => new Date(t + 8 * 3600e3).toISOString().slice(5, 16).replace('T', ' ');
async function render() {
  const s = await chrome.storage.local.get(['nextSlot', 'last', 'logs', 'running', 'shopReading', 'shopResult']);
  document.getElementById('next').textContent = s.nextSlot ? `${bj(s.nextSlot)}（北京时间）` : '还没排上';
  document.getElementById('last').textContent = s.last ? `${bj(s.last.at)} 采到${s.last.ok}/${s.last.total}个${s.last.stopped ? '，中断：' + s.last.stopped : ''}` : '还没有';
  const busy = s.running && Date.now() - (s.running.beat || s.running) < 20 * 60e3;
  document.getElementById('state').textContent = busy ? '正在采集，请不要关闭弹出的窗口' : '';
  const shopBusy = s.shopReading && Date.now() - s.shopReading < 60000;
  for (const id of ['try1', 'all']) document.getElementById(id).disabled = !!busy || !!shopBusy;
  document.getElementById('shop-read').disabled = !!busy || !!shopBusy;
  if (shopBusy) document.getElementById('shop-result').textContent = '正在试读这一页；遇到登录或验证会立即停止。';
  else if (s.shopResult) showShopResult(s.shopResult);
  document.getElementById('logs').textContent = (s.logs || []).slice(0, 30).join('\n') || '—';
}
const shopStatus = {
  planned: '已登记计划：打开1页。', ok: '读到前10条，请与销量排序页面逐项核对。',
  short_list: '本次搜索的商品少于10件，已列出全部结果。', empty_list: '本次搜索没有匹配的商品。',
  keyword_mismatch: '店铺跳转后的搜索词与输入不一致，已停止。',
  partial: '只读到部分商品，不能作为完整前10名。', sales_sort_unconfirmed: '未确认销量降序。请在店铺里选中销量降序，再用该页链接试读。',
  invalid_shop_url: '请填写HTTPS店铺首页或搜索页链接；不支持商品页、登录页或带账号参数的链接。',
  login_required: '出现登录页，已停止；本次不再试。', verification_required: '出现可见验证，已停止；请本人查看保留的页面。',
  scheduled_window: '当前在定时采集前后30分钟内，未开页。', collection_running: '商品采集尚未结束，试读已停止。',
  page_interval: '距离上次导航不足8秒，未开页。',
  trial_running: '已有一次试读正在进行。', interrupted: '电脑睡眠或等待中断，本次已停止。',
  shop_identity_mismatch: '页面店铺编号与输入链接不符，没有返回排名。',
  shop_identity_unconfirmed: '列表响应缺少店铺编号，无法核对输入的店铺。',
  unsupported_layout: '当前页面布局尚未支持，没有把推荐商品当作销量榜。',
  data_not_found: '等待结束，未找到可确认的店铺榜单。', open_failed: '开页失败，本次没有自动重试。',
  read_failed: '页面读取失败，本次没有自动重试。',
};
function showShopResult(result) {
  const lines = [shopStatus[result.status] || '读取未完成，请查看页面。'];
  if (result.at) lines.push(`${bj(result.at)}（北京时间）`);
  if (result.shop) lines.push(`${result.shop.name || '店名待确认'}｜店铺编号：${result.shop.shopId || '待确认'}`);
  for (const item of result.items || []) {
    lines.push(`${item.rank}. ${item.title}\n编号：${item.itemId}｜${item.priceText || '价格未读到'}｜${item.salesText || '销量未读到'}\n${item.sourceUrl}`);
  }
  document.getElementById('shop-result').replaceChildren(...lines.map(line => {
    const row = document.createElement('div');
    row.textContent = line;
    return row;
  }));
}
document.getElementById('shop-read').onclick = async () => {
  document.getElementById('shop-read').disabled = true;
  try {
    const result = await chrome.runtime.sendMessage({cmd: 'shop-read', url: document.getElementById('shop-url').value.trim(), keyword: document.getElementById('shop-keyword').value.trim()});
    showShopResult(result || {status: 'read_failed'});
  } catch (_) { showShopResult({status: 'read_failed'}); }
  finally { document.getElementById('shop-read').disabled = false; }
};
document.getElementById('try1').onclick = () => chrome.runtime.sendMessage({cmd: 'run', limit: 1}).then(render);
document.getElementById('all').onclick = () => {
  if (confirm('现在按清单采一轮？会弹出一个窗口依次打开全部商品，大约5分钟。')) chrome.runtime.sendMessage({cmd: 'run'}).then(render);
};
chrome.runtime.sendMessage({cmd: 'schedule'}).catch(() => {});
render();
setInterval(render, 2000);

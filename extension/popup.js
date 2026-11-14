const bj = t => new Date(t + 8 * 3600e3).toISOString().slice(5, 16).replace('T', ' ');
async function render() {
  const s = await chrome.storage.local.get(['nextSlot', 'last', 'logs', 'running']);
  document.getElementById('next').textContent = s.nextSlot ? `${bj(s.nextSlot)}（北京时间）` : '还没排上';
  document.getElementById('last').textContent = s.last ? `${bj(s.last.at)} 采到${s.last.ok}/${s.last.total}个${s.last.stopped ? '，中断：' + s.last.stopped : ''}` : '还没有';
  const busy = s.running && Date.now() - s.running < 20 * 60e3;
  document.getElementById('state').textContent = busy ? '正在采集，请不要关闭弹出的窗口' : '';
  for (const id of ['try1', 'all']) document.getElementById(id).disabled = !!busy;
  document.getElementById('logs').textContent = (s.logs || []).slice(0, 30).join('\n') || '—';
}
document.getElementById('try1').onclick = () => chrome.runtime.sendMessage({cmd: 'run', limit: 1}).then(render);
document.getElementById('all').onclick = () => {
  if (confirm('现在按清单采一轮？会弹出一个窗口依次打开全部商品，大约5分钟。')) chrome.runtime.sendMessage({cmd: 'run'}).then(render);
};
chrome.runtime.sendMessage({cmd: 'schedule'}).catch(() => {});
render();
setInterval(render, 2000);

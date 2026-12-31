// 复制成 config.local.js 再填。config.local.js 不进git。
// key 是服务器 /root/.config/tmall-feasibility/ingest-key 里的64位十六进制串，用来给上传请求签名。
// agent 是这台采集电脑的名字（小写字母、数字、连字符），如 mac、windows。
// account_id 是当前Chrome登录的淘宝账号标识（不同账号价格不混比，多机共用同账号填相同值）。
// batchSize / batchBreakSec：大批量采集时每采满 batchSize 个自动休眠 batchBreakSec 秒，避免连开上百页触发验证。
// slots 可以不填，默认北京时间0:30、12:00、20:30。
self.TPM_CONFIG = {
  server: 'http://8.159.157.142/monitor',
  key: '',
  agent: 'mac',
  account_id: 'default_88vip',
  batchSize: 20,
  batchBreakSec: 180,
};

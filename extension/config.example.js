// 复制成 config.local.js 再填。config.local.js 不进git。
// key 是服务器 /root/.config/tmall-feasibility/ingest-key 里的64位十六进制串，用来给上传请求签名。
// agent 是这台采集电脑的名字（小写字母、数字、连字符），飞书和采集记录里会写出来。
// slots 可以不填，默认北京时间0:30、12:00、20:30；两台电脑同时在用时错开，避免同一账号同时在两处打开淘宝。
self.TPM_CONFIG = {server: 'http://8.159.157.142/monitor', key: '', agent: 'mac'};
// 服务器那台：{server: 'http://127.0.0.1/monitor', key: '...', agent: 'server', slots: [[0, 45], [12, 15], [20, 45]]}

// 可见页面只用于判断是否被拦截。榜单来自hook收到的asynSearch响应。
// 整段由chrome.scripting传入页面，不能依赖扩展上下文或读取Cookie。
function readShopPage() {
  if (/^(login|passport)\./.test(location.hostname)) return {status: 'login_required'};
  const visible = el => {
    if (!el || !el.isConnected) return false;
    if (el.checkVisibility && !el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) return false;
    for (let node = el; node; node = node.parentElement) {
      const style = getComputedStyle(node);
      if (style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) return false;
    }
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const inView = el => {
    if (!visible(el)) return false;
    const r = el.getBoundingClientRect();
    return r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth;
  };
  const gatePatterns = [
    ['login_required', /亲，请登录|请先登录|登录后查看|扫码登录|密码登录/],
    ['verification_required', /请拖动.*滑块|拖动滑块|滑动验证|请完成.*验证|访问验证|验证失败|请输入验证码|安全验证/],
  ];
  // 不把整页文字返回扩展；只在可见文字节点上判断。账号昵称和收货地址不带出页面。
  if (document.body) {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (!inView(n.parentElement)) continue;
      const value = n.data.trim();
      for (const [status, pattern] of gatePatterns) if (pattern.test(value)) return {status};
      if (!/验证|滑块|登录|扫码|拖动/.test(value)) continue;
      let parent = n.parentElement;
      for (let i = 0; parent && i < 3 && parent !== document.body; i++, parent = parent.parentElement) {
        const parts = document.createTreeWalker(parent, NodeFilter.SHOW_TEXT);
        let combined = '';
        for (let part = parts.nextNode(); part && combined.length <= 100; part = parts.nextNode()) {
          if (inView(part.parentElement)) combined += part.data.trim();
        }
        if (combined.length <= 100)
          for (const [status, pattern] of gatePatterns) if (pattern.test(combined)) return {status};
      }
    }
  }
  for (const iframe of document.querySelectorAll('iframe[src]')) {
    if (!inView(iframe)) continue;
    try {
      const u = new URL(iframe.src);
      if (/^(login|passport)\./.test(u.hostname)) return {status: 'login_required'};
      if (/captcha|punish|nocaptcha/.test(u.hostname + u.pathname)) return {status: 'verification_required'};
    } catch (_) {}
  }
  if ([...document.querySelectorAll('#nocaptcha, .nc-container')].some(inView)) return {status: 'verification_required'};
  return window.__tpmShopList || {status: 'loading'};
}
if (typeof module !== 'undefined' && module.exports) module.exports = readShopPage;
else self.TPMReadShopPage = readShopPage;

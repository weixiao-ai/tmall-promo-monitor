// 扩展后台与离线测试共用的纯函数：Cookie昵称解码、补全空SKU价格、续采剩余计算。
(function (root) {
  // 淘宝昵称Cookie常混用%XX和\uXXXX，不用JSON.parse避免非法转义抛错
  function decodeCookieNick(raw) {
    if (!raw) return '';
    let v = String(raw);
    try { v = decodeURIComponent(v); } catch (e) {}
    v = v.replace(/\\u([0-9a-fA-F]{4})/g, (_, h) => String.fromCharCode(parseInt(h, 16)));
    return v.replace(/^"+|"+$/g, '').trim();
  }

  function hasMoney(priceObj) {
    if (!priceObj || typeof priceObj !== 'object') return false;
    const m = priceObj.priceMoney;
    return (typeof m === 'number' && m >= 0) || (typeof m === 'string' && /^\d+$/.test(m));
  }

  // 当首屏__ICE_APP_CONTEXT__里部分SKU缺price/subPrice，而页面后续发的pcdetail.data.adjust带回了sku2info时，
  // 按同商品itemId补全缺失的价格字段，不覆盖首屏已有价格。
  function mergeAdjustData(res, adjust) {
    if (!res || typeof res !== 'object' || !adjust || !adjust.sku2info) return {res, filledSkus: 0};
    const resItemId = String(res.item?.itemId || '');
    if (adjust.itemId && resItemId && String(adjust.itemId) !== resItemId) return {res, filledSkus: 0};
    const sku2info = res.skuCore?.sku2info;
    if (!sku2info || typeof sku2info !== 'object') return {res, filledSkus: 0};
    let filledSkus = 0;
    const nextSku2info = {...sku2info};
    for (const [sid, adjRow] of Object.entries(adjust.sku2info)) {
      if (!adjRow || typeof adjRow !== 'object') continue;
      const cur = nextSku2info[sid];
      if (!cur || typeof cur !== 'object') continue;
      const needPrice = !hasMoney(cur.price) && hasMoney(adjRow.price);
      const needSub = !hasMoney(cur.subPrice) && hasMoney(adjRow.subPrice);
      if (needPrice || needSub) {
        nextSku2info[sid] = {
          ...cur,
          ...(needPrice ? {price: adjRow.price} : {}),
          ...(needSub ? {subPrice: adjRow.subPrice} : {}),
        };
        filledSkus++;
      }
    }
    if (!filledSkus) return {res, filledSkus: 0};
    return {res: {...res, skuCore: {...res.skuCore, sku2info: nextSku2info}}, filledSkus};
  }

  // 计算中断轮次里尚未成功采到的商品，续采时跳过已成功的商品
  function remainingRows(rows, products) {
    const done = new Set((products || [])
      .filter(p => p.status === 'complete' || p.status === 'partial' || p.status === 'archiving')
      .map(p => p.watch_id));
    return (rows || []).filter(r => !done.has(r.watch_id));
  }

  const api = {decodeCookieNick, mergeAdjustData, remainingRows};
  if (typeof module !== 'undefined') module.exports = api;
  else root.TPMHelpers = api;
})(typeof self !== 'undefined' ? self : globalThis);

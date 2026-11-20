// 从商品首屏数据componentsVO读「已享受／可再享」两行。还在和页面上读到的两行逐个核对，扩展暂不使用（工单03）。
function readCouponRows(components) {
  const groups = components?.extensionInfoVO?.infos || [];
  // 只有分到淘宝这个实验的页面才分「已享受／可再享」两行；没分到时返回null，和「没有优惠」的空数组区分开
  if (!groups.some(g => String(g.hitCanBeEnjoyedAgainAbTest) === 'true')) return null;
  function texts(types) {
    const group = groups.find(g => types.includes(g.type));
    return (group?.items || []).map(item => {
      const parts = item.detail4Text?.length ? item.detail4Text.map(part => part.text) : item.text || [];
      return parts.filter(Boolean).join(',');
    });
  }
  const banners = (components.promotionBannerVO?.promotionBannerVOList || []).map(banner =>
    [banner.price ? '¥' + banner.price : '', banner.promotionTitle, banner.promotionSubTitle].filter(Boolean).join(' '));
  const rows = [
    {label: '已享受', items: [...banners, ...texts(['BIG_MARK_DOWN_COUPON', 'DAILY_COUPON'])]},
    {label: '可再享', items: texts(['CAN_BE_ENJOYED_AGAIN'])},
  ];
  return rows.map(row => ({label: row.label, items: [...new Set(row.items.filter(Boolean))]}))
    .filter(row => row.items.length);
}

if (typeof module !== 'undefined' && module.exports) module.exports = readCouponRows;

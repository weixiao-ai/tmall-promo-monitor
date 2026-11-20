// 商品详情首屏。分组、顺序和文案取自页面随文档下发的componentsVO。
function readCouponRows(components) {
  const groups = components?.extensionInfoVO?.infos || [];
  if (!groups.some(g => String(g.hitCanBeEnjoyedAgainAbTest) === 'true')) return [];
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

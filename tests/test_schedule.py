"""监测活动排期：哪天采哪些商品、读哪些店铺的榜、读到榜后活动商品怎么变。只测collector/schedule.py的入口函数。"""
import unittest

from collector import schedule as sch

OLAY = {'url': 'https://shop68491548.taobao.com/', 'keyword': '', 'top': 3}


def camp(**kw):
    c = {'id': 'c1', 'name': '双12', 'start': '2026-12-01', 'end': '2026-12-12', 'phases': [],
         'shops': [OLAY], 'links': [], 'excluded': [], 'members': {}}
    c.update(kw)
    return c


def ranked(*ids):
    return [{'rank': i + 1, 'itemId': pid, 'sourceUrl': f'https://detail.tmall.com/item.htm?id={pid}'} for i, pid in enumerate(ids)]


class ScheduleTest(unittest.TestCase):
    def test_skipped_link_does_not_promote_fourth_rank(self):
        c = camp()
        sch.apply_ranking([c], sch.shop_key(OLAY['url'], ''), ranked('1','2','3','4')[1:], '2026-12-01')
        self.assertEqual(set(c['members']), {'2','3'})

    def test_stage_follows_dates_with_seven_days_before(self):
        c = camp()
        self.assertEqual(sch.stage(c, '2026-11-23'), 'waiting')
        self.assertEqual(sch.stage(c, '2026-11-24'), 'pre')
        self.assertEqual(sch.stage(c, '2026-12-01'), 'live')
        self.assertEqual(sch.stage(c, '2026-12-12'), 'live')
        self.assertEqual(sch.stage(c, '2026-12-13'), 'ended')

    def test_live_products_every_round_pre_products_once_a_day(self):
        live = camp(id='c1', links=[{'product_id': '1', 'url': 'u1'}])
        pre = camp(id='c2', start='2026-12-05', end='2026-12-06', links=[{'product_id': '2', 'url': 'u2'}])
        today = '2026-12-01'
        self.assertEqual(sch.due_products([live, pre], today, collected_today=set()), ['1', '2'])
        self.assertEqual(sch.due_products([live, pre], today, collected_today={'1', '2'}), ['1'])

    def test_nothing_due_outside_any_window(self):
        c = camp(links=[{'product_id': '1', 'url': 'u1'}])
        self.assertEqual(sch.due_products([c], '2026-11-01', set()), [])
        self.assertEqual(sch.due_products([c], '2026-12-20', set()), [])
        self.assertEqual(sch.shops_due([c], '2026-12-20', set()), [])

    def test_excluded_product_not_collected_but_other_campaign_still_counts(self):
        a = camp(id='c1', links=[{'product_id': '1', 'url': 'u1'}], excluded=['1'])
        self.assertEqual(sch.due_products([a], '2026-12-01', set()), [])
        b = camp(id='c2', links=[{'product_id': '1', 'url': 'u1'}])
        self.assertEqual(sch.due_products([a, b], '2026-12-01', set()), ['1'])

    def test_each_shop_ranking_read_once_a_day(self):
        a, b = camp(id='c1'), camp(id='c2')
        due = sch.shops_due([a, b], '2026-12-01', read_today=set())
        self.assertEqual([s['key'] for s in due], [sch.shop_key(OLAY['url'], '')])
        self.assertEqual(sch.shops_due([a, b], '2026-12-01', read_today={due[0]['key']}), [])

    def test_ranking_adds_new_top_items_and_keeps_dropped_ones(self):
        c = camp()
        key = sch.shop_key(OLAY['url'], '')
        sch.apply_ranking([c], key, ranked('1', '2', '3', '4'), '2026-11-24')
        self.assertEqual(sorted(c['members']), ['1', '2', '3'])  # 只取前3名
        sch.apply_ranking([c], key, ranked('5', '1', '2'), '2026-11-25')
        self.assertEqual(sorted(c['members']), ['1', '2', '3', '5'])  # 3掉榜了也留着
        self.assertEqual(c['members']['5'], {'shop': key, 'first': '2026-11-25', 'best': 1})
        self.assertEqual(c['members']['1']['best'], 1)

    def test_ranking_only_touches_campaigns_in_window_that_follow_the_shop(self):
        ended = camp(id='c1', end='2026-11-30', start='2026-11-20')
        other = camp(id='c2', shops=[{'url': 'https://xiaomi.tmall.com/', 'keyword': '净水器', 'top': 10}])
        sch.apply_ranking([ended, other], sch.shop_key(OLAY['url'], ''), ranked('1'), '2026-12-01')
        self.assertEqual((ended['members'], other['members']), ({}, {}))

    def test_same_product_in_two_campaigns_collected_once(self):
        a = camp(id='c1', links=[{'product_id': '1', 'url': 'u1'}])
        b = camp(id='c2', members={'1': {'shop': 'k', 'first': '2026-11-24', 'best': 2}})
        self.assertEqual(sch.due_products([a, b], '2026-12-01', set()), ['1'])


if __name__ == '__main__':
    unittest.main()

"""复盘汇总的测试：只通过recap()这一个入口测，输入是网页后台state里的商品结构。"""
import unittest

from collector.recap import recap


def obs(time, displayed, before=448, offers=()):
    return {'time': time, 'before': before, 'displayed': displayed, 'displayed_label': '平台加补后',
            'offers': [{'label': x, 'state': 'applied'} for x in offers]}


def product(skus, galleries=(), runs=(), events=(), pid='100', wid='w001'):
    return {'id': pid, 'watch_id': wid, 'title': '测试商品', 'shop': '测试店', 'collected': True,
            'skus': skus, 'galleries': list(galleries), 'runs': list(runs), 'events': list(events)}


def event(prev, time, kind, subject, before=None, after=None, display_changed=None):
    """入库时算好的一条变化（MySQL的dwd_change_event）。"""
    return {'from': prev, 'time': time, 'type': kind, 'subject': subject, 'before': before, 'after': after,
            'display_changed': display_changed}


# 北京时间：10-30 12:00、11-01 12:00、11-02 00:30、11-02 12:00
T0, T1, T2, T3 = ('2026-10-30T04:00:00+00:00', '2026-11-01T04:00:00+00:00',
                  '2026-11-01T16:30:00+00:00', '2026-11-02T04:00:00+00:00')
CAMPAIGN = {'id': 'c1', 'name': '双11', 'start': '2026-11-01', 'end': '2026-11-11', 'phases': []}


class RecapTest(unittest.TestCase):
    def test_later_sku_and_future_prices_do_not_rewrite_campaign(self):
        after = '2026-12-01T00:00:00+00:00'
        p = product([{'id': 'a', 'name': 'A', 'obs': [obs(T1, 100), obs(T2, None), obs(after, 300)]},
                     {'id': 'b', 'name': 'B', 'obs': [obs(after, 10)]}])
        r = recap([p], CAMPAIGN)['rows'][0]
        self.assertEqual((r['rep']['id'], r['low']['price'], r['now']), ('a', 100, None))
        self.assertEqual((r['priced_runs'], r['total_runs']), (1, 2))

    def test_return_to_original_cover_and_missing_archive(self):
        p = product([{'id': 'a', 'name': 'A', 'obs': [obs(t, 100) for t in (T1, T2, T3)]}],
                    runs=[{'time': t, 'cover': x} for t, x in zip((T1,T2,T3), ('A','B','A'))])
        self.assertEqual(recap([p])['rows'][0]['cover'], 'A')
        p['runs'][-1]['cover'] = None
        self.assertIsNone(recap([p])['rows'][0]['cover'])

    def test_no_skus_still_keeps_offer_evidence(self):
        p = product([], runs=[{'time': T1, 'offers': [{'label': '满减'}], 'pv': 3}])
        r = recap([p], CAMPAIGN)['rows'][0]
        self.assertEqual((r['used'], r['priced_runs'], r['total_runs']), (['满减'], 0, 1))
        self.assertIsNone(r['low'])

    def test_baseline_low_and_drop(self):
        sku = {'id': 's1', 'name': '50ml', 'obs': [obs(T0, 400), obs(T1, 355), obs(T2, 330), obs(T3, 340)]}
        row = recap([product([sku])], CAMPAIGN)['rows'][0]
        self.assertEqual(row['baseline']['price'], 400)
        self.assertEqual(row['low']['price'], 330)
        self.assertEqual(row['low']['time'], T2)
        self.assertEqual(row['drop'], 70)
        self.assertEqual(row['now']['price'], 340)

    def test_no_baseline_when_nothing_collected_before_campaign(self):
        sku = {'id': 's1', 'name': '50ml', 'obs': [obs(T1, 355), obs(T3, 330)]}
        row = recap([product([sku])], CAMPAIGN)['rows'][0]
        self.assertIsNone(row['baseline'])
        self.assertIsNone(row['drop'])
        self.assertEqual(row['low']['price'], 330)

    def test_days_use_beijing_date_and_lowest_price_of_the_day(self):
        sku = {'id': 's1', 'name': '50ml', 'obs': [obs(T1, 355), obs(T2, 330), obs(T3, 340)]}
        out = recap([product([sku])], CAMPAIGN)
        self.assertEqual(out['days'], ['2026-11-01', '2026-11-02'])
        d1, d2 = out['rows'][0]['days']['2026-11-01'], out['rows'][0]['days']['2026-11-02']
        self.assertEqual((d1['price'], d1['trend']), (355, None))
        self.assertEqual((d2['price'], d2['trend'], d2['varied']), (330, 'down', True))
        self.assertEqual(len(d2['runs']), 2)

    def test_manual_main_sku_wins_over_cheapest(self):
        small = {'id': 's1', 'name': '小样', 'obs': [obs(T1, 59)]}
        full = {'id': 's2', 'name': '正装', 'sku_ids': ['s2', 's3'], 'obs': [obs(T1, 355)]}
        p = product([small, full])
        auto = recap([p], CAMPAIGN)['rows'][0]
        self.assertEqual((auto['rep']['name'], auto['rep']['auto']), ('小样', True))
        manual = recap([p], CAMPAIGN, meta={'w001': {'main_sku': 's3', 'group': '精华'}})['rows'][0]
        self.assertEqual((manual['rep']['name'], manual['rep']['auto']), ('正装', False))
        self.assertEqual(manual['group'], '精华')

    def test_promo_events_counted_and_used_offers_from_latest_parser(self):
        sku = {'id': 's1', 'name': '50ml', 'obs': [
            obs(T1, 355), obs(T2, 355, offers=['满200减25']), obs(T3, 355, offers=['满200减25', '送赠品'])]}
        runs = [{'time': T1, 'pv': 1}, {'time': T2, 'pv': 3}, {'time': T3, 'pv': 3}]
        out = recap([product([sku], runs=runs, events=[event(T2, T3, '新优惠', '送赠品')])], CAMPAIGN)
        row = out['rows'][0]
        self.assertEqual(row['promo_changes'], 1)
        self.assertEqual(row['used'], ['满200减25', '送赠品'])
        self.assertEqual([e['added'] for e in out['events']], [['送赠品']])
        self.assertTrue(row['days']['2026-11-02']['promo'])

    def test_rep_price_change_reads_prices_from_its_observations(self):
        sku = {'id': 's1', 'name': '50ml', 'obs': [obs(T1, 355), obs(T3, 330)]}
        out = recap([product([sku], events=[event(T1, T3, '改价', 's1', display_changed=1)])], CAMPAIGN)
        self.assertEqual(out['events'][0]['price'], {'label': '平台加补后', 'before_label': '平台加补后',
                                                     'before': 355, 'after': 330, 'diff': -25})

    def test_cover_change_and_other_sku_moves_become_one_event(self):
        rep = {'id': 's1', 'name': '黑色', 'obs': [obs(T1, 300), obs(T3, 300)]}
        other = {'id': 's2', 'name': '白色（3个尺码）', 'sku_ids': ['a', 'b', 'c'], 'obs': [obs(T1, 500), obs(T3, 480)]}
        galleries = [{'time': T1, 'images': ['aaa', 'x']}, {'time': T3, 'images': ['bbb', 'x']}]
        events = [event(T1, T3, '换主图', 'cover', 'aaa', 'bbb')] + [event(T1, T3, '改价', x, display_changed=1) for x in 'abc']
        out = recap([product([rep, other], galleries, events=events)], CAMPAIGN)
        self.assertEqual(len(out['events']), 1)
        e = out['events'][0]
        self.assertIsNone(e['price'])
        self.assertEqual(e['others'], 3)
        self.assertEqual(e['cover'], {'before': 'aaa', 'after': 'bbb'})
        self.assertEqual(out['rows'][0]['cover_changes'], 1)

    def test_reviewed_image_mechanisms_listed(self):
        sku = {'id': 's1', 'name': '50ml', 'obs': [obs(T1, 355)]}
        galleries = [{'time': T1, 'images': ['aaa']}]
        reviewed = {'aaa': {'verdict': 'ok', 'mechs': [{'type': '加量', 'evidence_text': '买1享3件正装量'}]}}
        row = recap([product([sku], galleries)], CAMPAIGN, reviewed=reviewed)['rows'][0]
        self.assertEqual(row['image_mechs'], ['加量：买1享3件正装量'])

    def test_without_campaign_covers_all_data(self):
        sku = {'id': 's1', 'name': '50ml', 'obs': [obs(T0, 400), obs(T3, 340)]}
        out = recap([product([sku])])
        self.assertEqual(out['days'][0], '2026-10-30')
        self.assertIsNone(out['rows'][0]['baseline'])
        self.assertEqual(out['rows'][0]['low']['price'], 340)

    def test_only_before_price_change_and_other_kinds_not_in_recap(self):
        rep = {'id': 's1', 'name': '50ml', 'obs': [obs(T1, 300), obs(T3, 300)]}
        events = [event(T1, T3, '改价', 's1', display_changed=0), event(T1, T3, '换图', 'detail'),
                  event(T1, T3, '参数变化', '功效', '保湿', '美白')]
        self.assertEqual(recap([product([rep], events=events)], CAMPAIGN)['events'], [])


if __name__ == '__main__':
    unittest.main()

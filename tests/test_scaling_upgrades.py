"""验证四大优化维度与无活动期试采：异步归档、任务租约队列、分层排期+列表预筛、外部数据适配器。"""
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from collector import external_ingest, ingest, queue, schedule


def _sample_res(item_id='526498885740'):
    return {
        'item': {'itemId': item_id},
        'seller': {'shopId': '68491548', 'sellerId': '123', 'shopName': 'OLAY官方旗舰店'},
        'skuBase': {'props': [{'pid': '1', 'values': [{'vid': '2', 'name': '50ml'}]}],
                    'skus': [{'skuId': '9001', 'propPath': '1:2'}]},
        'skuCore': {'sku2info': {'9001': {'price': {'priceTitle': '优惠前', 'priceMoney': '50500', 'priceText': '505'},
                                          'subPrice': {'priceTitle': '店铺优惠后', 'priceMoney': '42900', 'priceText': '429'},
                                          'quantityText': '有货'}}},
        'componentsVO': {
            'titleVO': {'title': {'title': 'OLAY小白瓶'}},
            'priceVO': {'price': {'priceTitle': '优惠前', 'priceMoney': '50500', 'priceText': '505'},
                        'extraPrice': {'priceTitle': '店铺优惠后', 'priceMoney': '42900', 'priceText': '429'}},
            'headImageVO': {'images': ['https://img.alicdn.com/a.jpg', 'https://img.alicdn.com/b.jpg']},
        },
    }


class ScalingUpgradesTest(unittest.TestCase):
    def test_probe_watchlist_falls_back_when_no_active_campaign(self):
        with tempfile.TemporaryDirectory() as tmp:
            all_rows = [
                {'watch_id': 'w001', 'product_id': '111', 'source_url': 'https://detail.tmall.com/item.htm?id=111'},
                {'watch_id': 'w002', 'product_id': '222', 'source_url': 'https://detail.tmall.com/item.htm?id=222'},
            ]
            svc = ingest.Ingest(tmp, rows=lambda: all_rows, archive=lambda o, r: o, due=lambda: [])
            self.assertEqual(svc.watchlist(), [])
            probed = svc.probe_watchlist(limit=1)
            self.assertEqual([r['watch_id'] for r in probed], ['w001'])

    def test_async_archive_returns_fast_and_settles_on_finish(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = [{'watch_id': 'w001', 'product_id': '526498885740',
                     'source_url': 'https://detail.tmall.com/item.htm?id=526498885740'}]
            gate = threading.Event()

            def slow_archive(img, root):
                gate.wait(2)
                return {**img, 'status': 'ok', 'sha256': 'a' * 64}

            after_runs = []
            svc = ingest.Ingest(tmp, rows=lambda: rows, archive=slow_archive,
                                after=lambda rid: after_runs.append(rid), async_archive=True)
            t0 = time.monotonic()
            out = svc.item({
                'run_id': '20261231T080000Z', 'watch_id': 'w001', 'status': 'ok',
                'login_state': 'page_shows_logged_in', 'res': _sample_res(),
                'agent': 'windows', 'account_id': 'vip_main',
            })
            self.assertEqual(out['status'], 'archiving')
            self.assertEqual(out['queued_images'], 2)
            self.assertLess(time.monotonic() - t0, 1.0)

            gate.set()
            fin = svc.finish({'run_id': '20261231T080000Z', 'products': [{'watch_id': 'w001'}],
                              'agent': 'windows', 'account_id': 'vip_main'})
            self.assertEqual(fin['products'], 1)
            self.assertEqual(after_runs, ['20261231T080000Z'])
            obs = json.loads((Path(tmp) / 'full/20261231T080000Z/w001/observation.json').read_text())
            self.assertEqual(obs['status'], 'complete')
            self.assertEqual(obs['account_id'], 'vip_main')
            self.assertTrue(all(i['sha256'] == 'a' * 64 for i in obs['observation']['images']))

    def test_task_queue_priority_lease_expiry_and_account_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            q = queue.TaskQueue(Path(tmp) / 'queue.json', lease_seconds=60, max_attempts=2)
            rows = [
                {'watch_id': 'w001', 'product_id': 'p_long', 'source_url': 'u1'},
                {'watch_id': 'w002', 'product_id': 'p_chg', 'source_url': 'u2'},
                {'watch_id': 'w003', 'product_id': 'p_core', 'source_url': 'u3'},
            ]
            tiers = {'p_long': 'longtail', 'p_chg': 'changed', 'p_core': 'core'}
            st = q.start(rows, mode='scheduled', agent='windows', account_id='acct_a', tiers=tiers, now=1000)
            self.assertEqual(st['total'], 3)
            self.assertFalse(st['joined'])

            # 同账号第二台机器加入同一队列
            st2 = q.start(rows, mode='scheduled', agent='mac', account_id='acct_a', tiers=tiers, now=1010)
            self.assertTrue(st2['joined'])
            self.assertEqual(st2['run_id'], st['run_id'])

            # 不同账号不能混领
            st_b = q.start(rows[:1], mode='scheduled', agent='mac', account_id='acct_b', now=1015)
            self.assertFalse(st_b['joined'])
            self.assertNotEqual(st_b['run_id'], st['run_id'])

            # 领取顺序按 core -> changed -> longtail
            c1 = q.claim(st['run_id'], 'windows', 1, now=1020)
            self.assertEqual(c1['tasks'][0]['watch_id'], 'w003')
            q.complete(st['run_id'], 'w003', 'archiving')

            c2 = q.claim(st['run_id'], 'mac', 1, now=1025)
            self.assertEqual(c2['tasks'][0]['watch_id'], 'w002')
            # 模拟 mac 掉线超过租约时间，w002 被自动回收重派
            c3 = q.claim(st['run_id'], 'windows', 1, now=1090)
            self.assertEqual(c3['tasks'][0]['watch_id'], 'w002')
            self.assertEqual(c3['tasks'][0]['attempts'], 2)

            closed = q.close(st['run_id'], stopped='verification_required')
            self.assertEqual([r['watch_id'] for r in closed['remaining_rows']], ['w002', 'w001'])

    def test_smart_cadence_and_ranking_diff(self):
        prev = [
            {'rank': 1, 'itemId': '101', 'priceText': '299'},
            {'rank': 8, 'itemId': '108', 'priceText': '199'},
            {'rank': 12, 'itemId': '112', 'priceText': '99'},
        ]
        curr = [
            {'rank': 1, 'itemId': '101', 'priceText': '299'},
            {'rank': 8, 'itemId': '108', 'priceText': '169'},  # 标面价变化
            {'rank': 12, 'itemId': '112', 'priceText': '99'},
            {'rank': 15, 'itemId': '115', 'priceText': '88'},  # 新进榜
        ]
        diff = schedule.diff_ranking(prev, curr)
        self.assertEqual(diff['changed_ids'], ['108', '115'])
        self.assertEqual(diff['details']['108']['reason'], 'price')
        self.assertEqual(diff['details']['115']['reason'], 'new')

        camp = {
            'id': 'c1', 'name': '年货节', 'start': '2026-12-30', 'end': '2027-01-05',
            'cadence': 'smart', 'core_top': 5,
            'links': [{'product_id': '101', 'url': 'u101'}],
            'shops': [],
            'members': {
                '108': {'shop': 's|', 'first': '2026-12-30', 'best': 8},
                '112': {'shop': 's|', 'first': '2026-12-30', 'best': 12},
            },
            'excluded': [],
        }
        # 今天第一轮：全部都采
        self.assertEqual(schedule.due_products([camp], '2026-12-31', set(), list_changed=diff['changed_ids']),
                         ['101', '108', '112'])
        # 今天第二轮（全部已采过1次）：核心101和列表异动108继续采，长尾无变化112跳过
        self.assertEqual(schedule.due_products([camp], '2026-12-31', {'101', '108', '112'},
                                               list_changed=diff['changed_ids']), ['101', '108'])
        tiers = schedule.item_tiers([camp], '2026-12-31', list_changed=diff['changed_ids'])
        self.assertEqual(tiers, {'101': 'core', '108': 'changed', '112': 'longtail'})

    def test_external_ingest_normalizes_and_isolates_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            wl = Path(tmp) / 'watchlist.csv'
            wl.write_text('watch_id,product_id,source_url,shop_hint,category_hint\n'
                          'w001,526498885740,https://detail.tmall.com/item.htm?id=526498885740,OLAY,精华\n')
            records = [{
                'product_id': '526498885740', 'sku_id': 's1', 'sku_name': '50ml',
                'title': 'OLAY小白瓶', 'shop_name': 'OLAY官方旗舰店',
                'list_price_yuan': '505', 'promo_price_yuan': '429', 'promos': '官方立减15%',
            }]
            out = external_ingest.import_external(records, 'mojing', Path(tmp) / 'results', wl,
                                                  run_id='20261231T090000Z')
            self.assertEqual(out['imported'], 1)
            obs = json.loads((Path(tmp) / 'results/full/20261231T090000Z/w001/observation.json').read_text())
            self.assertEqual(obs['collector'], 'external_api')
            self.assertEqual(obs['account_id'], 'external:mojing')
            self.assertEqual(obs['vip_status'], 'not_applicable')
            self.assertEqual(obs['observation']['skus'][0]['sub_price']['fen'], 42900)


if __name__ == '__main__':
    unittest.main()

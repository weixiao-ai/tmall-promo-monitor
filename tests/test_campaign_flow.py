"""监测活动整条链路：网页存活动 → 扩展问要读哪些店的榜 → 上传榜单 → 这一轮要采的商品。
走collector/web.py里扩展和网页实际调用的函数，文件放在临时目录。"""
import os
import tempfile
import unittest
from pathlib import Path

from collector import web

OLD = 'https://detail.tmall.com/item.htm?id=526498885740&spm=a1z10'


def item(rank, pid):
    return {'rank': rank, 'itemId': pid, 'title': f'商品{pid}', 'sourceUrl': f'https://detail.tmall.com/item.htm?id={pid}&spm=shop'}


class CampaignFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cwd = os.getcwd()
        os.chdir(self.tmp.name)
        Path('data/feasibility').mkdir(parents=True)
        Path('data/feasibility/watchlist.csv').write_text(
            f'watch_id,product_id,source_url,shop_hint,category_hint\nw001,526498885740,{OLD},,\n')
        self.today = web.bj_today
        web.bj_today = lambda: '2026-11-25'  # 双12开始前7天之内

    def tearDown(self):
        web.bj_today = self.today
        os.chdir(self.cwd)
        self.tmp.cleanup()

    def save(self, **kw):
        c = {'name': '双12', 'start': '2026-12-01', 'end': '2026-12-12',
             'shops': [{'url': 'https://shop68491548.taobao.com/search.htm', 'keyword': '', 'top': 5}], 'links': [OLD]}
        c.update(kw)
        return web.save_campaigns({'campaigns': [c]})[0]

    def test_ranking_turns_into_products_to_collect(self):
        self.save()
        self.assertEqual([r['product_id'] for r in web.due_rows()], ['526498885740'])  # 还没读榜，只有指定链接
        shops = web.shops_due()
        self.assertEqual([s['url'] for s in shops], ['https://shop68491548.taobao.com/'])
        web.save_ranking({'key': shops[0]['key'], 'status': 'ok', 'shopId': '68491548',
                          'items': [item(1, '526498885740'), item(2, '17798564300')]})
        self.assertEqual(web.shops_due(), [])  # 今天读过了
        self.assertEqual({r['product_id'] for r in web.due_rows()}, {'526498885740', '17798564300'})
        new = next(r for r in web.read_watchlist(web.WATCHLIST) if r['product_id'] == '17798564300')
        self.assertTrue(new['source_url'].endswith('spm=shop'))  # 新商品用榜单上的原链接登记

    def test_saving_from_web_keeps_ranked_products(self):
        c = self.save()
        web.save_ranking({'key': web.shops_due()[0]['key'], 'status': 'ok', 'items': [item(1, '17798564300')]})
        c = web.load_json(web.CAMPAIGNS, [])[0]
        self.save(id=c['id'], members={}, excluded=['17798564300'])
        self.assertIn('17798564300', web.load_json(web.CAMPAIGNS, [])[0]['members'])
        self.assertEqual([r['product_id'] for r in web.due_rows()], ['526498885740'])

    def test_failed_ranking_counts_as_read_but_adds_nothing(self):
        self.save(links=[])
        web.save_ranking({'key': web.shops_due()[0]['key'], 'status': 'unknown_layout', 'items': []})
        self.assertEqual((web.shops_due(), web.due_rows()), ([], []))


    def test_bad_card_skipped_rest_of_ranking_kept(self):
        self.save(links=[])
        hk = {'rank': 1, 'itemId': '1', 'title': '天猫国际', 'sourceUrl': 'https://detail.tmall.hk/hk/item.htm?id=1'}
        out = web.save_ranking({'key': web.shops_due()[0]['key'], 'status': 'ok', 'items': [hk, item(2, '17798564300')]})
        self.assertEqual(out, {'new': 1, 'skipped': 1, 'changed': 1})
        self.assertEqual([r['product_id'] for r in web.due_rows()], ['17798564300'])

    def test_ranking_for_shop_removed_meanwhile_is_ignored_not_error(self):
        self.save()
        key = web.shops_due()[0]['key']
        c = web.load_json(web.CAMPAIGNS, [])[0]
        self.save(id=c['id'], shops=[])
        self.assertEqual(web.save_ranking({'key': key, 'status': 'ok', 'items': [item(1, '17798564300')]})['new'], 0)

    def test_failed_reading_does_not_replace_good_ranking_of_the_day(self):
        self.save(links=[])
        key = web.shops_due()[0]['key']
        web.save_ranking({'key': key, 'status': 'ok', 'items': [item(1, '17798564300')]})
        web.save_ranking({'key': key, 'status': 'unknown_layout', 'items': []})
        self.assertEqual(web.load_rankings()[key][0]['status'], 'ok')

    def test_removing_shop_stops_its_ranked_products(self):
        c = self.save()
        web.save_ranking({'key': web.shops_due()[0]['key'], 'status': 'ok', 'items': [item(1, '17798564300')]})
        self.save(id=c['id'], shops=[], excluded=['17798564300'])
        c = web.load_json(web.CAMPAIGNS, [])[0]
        self.assertEqual((c['members'], c['excluded']), ({}, []))
        self.assertEqual([r['product_id'] for r in web.due_rows()], ['526498885740'])

    def test_more_than_100_products_all_registered(self):
        links = [f'https://detail.tmall.com/item.htm?id={600000000000 + i}' for i in range(120)]
        self.save(shops=[], links=links[:50])
        web.add_products('\n'.join(links))
        self.assertEqual(len(web.read_watchlist(web.WATCHLIST)), 121)

    def test_shop_links_normalized_and_non_shop_pages_rejected(self):
        shop = lambda u: self.save(shops=[{'url': u, 'keyword': '  净水器 ', 'top': 10}])['shops'][0]
        self.assertEqual(shop('https://store.taobao.com/shop/view_shop.htm?shop_id=68491548')['url'], 'https://shop68491548.taobao.com/')
        self.assertEqual(shop('xiaomi.tmall.com/search.htm?q=1'), {'url': 'https://xiaomi.tmall.com/', 'keyword': '净水器', 'top': 10})
        for bad in ('https://s.taobao.com/search?q=olay', 'https://login.taobao.com/', 'https://list.tmall.com/x', 'https://detail.tmall.com/item.htm?id=1'):
            with self.assertRaises(ValueError):
                shop(bad)


if __name__ == '__main__':
    unittest.main()

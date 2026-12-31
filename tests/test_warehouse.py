"""入库拆行的测试：采集记录拆成DWD各表的行、活动配置拆成维度行。不连数据库。"""
import unittest

import json

from collector.warehouse import capture_rows, change_rows, config_rows, mechanism_rows


def image(role, position, sha, sku_id=None, status='ok'):
    return {'role': role, 'position': position, 'sku_id': sku_id, 'source_url': f'https://img/{sha}.jpg',
            'downloaded_at': '2026-12-01T04:00:15+00:00', 'status': status, 'sha256': sha, 'byte_size': 10,
            'width': 800, 'height': 800, 'format': 'JPEG', 'server_relative_path': f'images/{sha}.jpg'}


def record(images=(), promos=(), status='complete', with_obs=True):
    rec = {'run_id': '20261201T040000Z', 'watch_id': 'w001', 'product_id': '100', 'status': status,
           'started_at': '2026-12-01T04:00:00.266Z', 'observed_at': '2026-12-01T04:00:14.398Z',
           'screenshot': {'path': 'first-screen.jpg'}}
    if with_obs:
        rec['observation'] = {
            'item': {'item_id': '100', 'title': '测试精华', 'sales_text': '已售 1万+'},
            'shop': {'shopId': '9', 'sellerId': '8', 'shopName': '测试旗舰店', 'sellerType': 'B'},
            'skus': [{'sku_id': 's1', 'name': '50ml', 'prop_path': '1:2',
                      'price': {'label': '优惠前', 'fen': 50500, 'text': '505', 'qualifier': None},
                      'sub_price': {'label': '平台加补后', 'fen': 40400, 'text': '404', 'qualifier': None},
                      'stock_text': '有货', 'limit': '3'}],
            'page_price': {'price': {'label': '优惠前', 'fen': 50500, 'text': '505', 'qualifier': '起'},
                           'extra_price': None},
            'campaign_belt': {'start': None, 'end': None}, 'promos': list(promos), 'rank': {},
            'detail_image_total': 3, 'images': list(images), 'dom_check': {'match': True},
            'page_coupon_rows': [{'label': '已享受', 'items': ['官方立减15%']}, {'label': '可再享', 'items': []}],
            'props': [{'title': '功效', 'value': '保湿'}]}
    return rec


class CaptureRows(unittest.TestCase):
    def test_price_labels_copied_from_page(self):
        rows = capture_rows(record(), 'mac')
        sku = rows['dwd_sku_price'][0]
        self.assertEqual((sku['price_label'], sku['price_fen'], sku['sub_price_label'], sku['sub_price_fen']),
                         ('优惠前', 50500, '平台加补后', 40400))
        cap = rows['dwd_item_capture'][0]
        self.assertEqual((cap['slot'], str(cap['bj_date']), cap['agent'], cap['shop_id']),
                         ('12:00', '2026-12-01', 'mac', '9'))
        self.assertIsNone(cap['extra_price_fen'])

    def test_promo_countdown_removed_but_raw_kept(self):
        promo = {'source_type': 'X', 'group_title': '优惠', 'text': '17元红包21:38', 'sku_scope': 'product',
                 'state': 'applied', 'included_in_displayed_price': 'unknown'}
        p = capture_rows(record(promos=[promo]), None)['dwd_promo'][0]
        self.assertEqual((p['promo_text'], p['raw_text'], p['account_specific']), ('17元红包', '17元红包21:38', None))

    def test_sku_images_with_same_position_all_kept_in_order(self):
        imgs = [image('sku', 1, 'a', 's1'), image('sku', 1, 'b', 's2'), image('gallery', 1, 'c')]
        rows = capture_rows(record(images=imgs), None)
        self.assertEqual([(r['seq'], r['sha256'], r['sku_id']) for r in rows['dwd_image_occurrence']],
                         [(1, 'a', 's1'), (2, 'b', 's2'), (3, 'c', None)])
        cap = rows['dwd_item_capture'][0]
        self.assertEqual(cap['cover_sha256'], 'c')
        self.assertIsNotNone(cap['sku_image_fingerprint'])
        self.assertIsNone(cap['detail_fingerprint'])

    def test_no_fingerprint_when_a_download_failed(self):
        imgs = [image('gallery', 1, 'a', status='failed'), image('gallery', 2, 'b'), image('detail', 1, 'c')]
        rows = capture_rows(record(images=imgs), None)
        cap = rows['dwd_item_capture'][0]
        self.assertEqual((cap['gallery_fingerprint'], cap['cover_sha256']), (None, None))
        self.assertIsNotNone(cap['detail_fingerprint'])
        self.assertIsNone(rows['dwd_image_occurrence'][0]['sha256'])
        self.assertEqual([r['sha256'] for r in rows['dim_image']], ['b', 'c'])

    def test_fingerprint_changes_with_order(self):
        a = capture_rows(record(images=[image('gallery', 1, 'a'), image('gallery', 2, 'b')]), None)
        b = capture_rows(record(images=[image('gallery', 1, 'b'), image('gallery', 2, 'a')]), None)
        self.assertNotEqual(a['dwd_item_capture'][0]['gallery_fingerprint'],
                            b['dwd_item_capture'][0]['gallery_fingerprint'])

    def test_failed_capture_keeps_status_row_only(self):
        rows = capture_rows(record(status='login_required', with_obs=False), None)
        self.assertEqual(rows['dwd_item_capture'][0]['status'], 'login_required')
        self.assertEqual(sum(len(v) for v in rows.values()), 1)

    def test_props_promos_and_price_flags_on_capture(self):
        promo = {'source_type': 'X', 'group_title': '优惠', 'text': '17元红包21:38', 'sku_scope': 'product',
                 'state': 'applied', 'included_in_displayed_price': 'unknown'}
        rows = capture_rows(record(promos=[promo, {**promo, 'text': '17元红包'}]), None)
        cap = rows['dwd_item_capture'][0]
        self.assertEqual(json.loads(cap['props_json']), [{'title': '功效', 'value': '保湿'}])
        self.assertEqual([x['label'] for x in json.loads(cap['promos_json'])], ['17元红包'])
        self.assertEqual(cap['parser_version'], 3)
        sku = rows['dwd_sku_price'][0]
        self.assertEqual((sku['has_price'], sku['slot']), (True, '12:00'))


def run(i, skus=None, promos=(), images=(), props=None, belt_end=None, status='complete'):
    """同一个watch_id的第i次采集，每次间隔一小时。skus：{sku_id: (优惠前分, 主显示分)}。"""
    rec = record(images=images, promos=promos, status=status)
    rec['run_id'] = f'20261201T{i:02d}0000Z'
    rec['observed_at'] = f'2026-12-01T{i:02d}:00:14.398Z'
    obs = rec['observation']
    obs['skus'] = [{**obs['skus'][0], 'sku_id': sid, 'name': f'规格{sid}',
                    'price': {'label': '优惠前', 'fen': a, 'text': '', 'qualifier': None},
                    'sub_price': {'label': '平台加补后', 'fen': b, 'text': '', 'qualifier': None}}
                   for sid, (a, b) in (skus or {'s1': (50500, 40400)}).items()]
    obs['campaign_belt'] = {'start': None, 'end': belt_end}
    if props is None:
        obs.pop('props')
    else:
        obs['props'] = [{'title': k, 'value': v} for k, v in props.items()]
    return capture_rows(rec, None)


def promo(text):
    return {'source_type': 'X', 'group_title': '优惠', 'text': text, 'sku_scope': 'product',
            'state': 'applied', 'included_in_displayed_price': 'unknown'}


def kinds(events):
    return sorted((e['run_id'][9:11], e['change_type'], e['subject']) for e in events)


class ChangeRows(unittest.TestCase):
    def test_price_change_and_empty_price_skipped(self):
        caps = [run(1), run(2, {'s1': (50500, 39900)}), run(3, {'s1': (None, None)}), run(4, {'s1': (50500, 39900)})]
        events = change_rows(caps)
        self.assertEqual(kinds(events), [('02', '改价', 's1')])
        e = events[0]
        self.assertEqual((e['diff_fen'], e['display_changed'], e['prev_run_id']), (-500, True, '20261201T010000Z'))

    def test_missing_display_amount_is_not_a_price_change(self):
        self.assertEqual(change_rows([run(1), run(2, {'s1': (50500, None)}), run(3)]), [])

    def test_only_before_price_change_is_not_display_change(self):
        e = change_rows([run(1), run(2, {'s1': (52000, 40400)})])[0]
        self.assertEqual((e['change_type'], e['display_changed'], e['diff_fen']), ('改价', False, 1500))

    def test_failed_capture_is_skipped_when_pairing(self):
        events = change_rows([run(1), run(2, status='login_required'), run(3, {'s1': (50500, 39900)})])
        self.assertEqual(events[0]['prev_run_id'], '20261201T010000Z')

    def test_sku_removed_only_after_two_misses(self):
        two = {'s1': (50500, 40400), 's2': (60000, 50000)}
        caps = [run(1, two), run(2, two), run(3), run(4), run(5, two)]
        self.assertEqual(kinds(change_rows(caps)), [('04', '规格下架', 's2'), ('05', '规格新增', 's2')])

    def test_promos_compared_only_with_same_parser_version(self):
        caps = [run(1, promos=[promo('满200减20')]), run(2, promos=[promo('17元红包21:38')])]
        self.assertEqual(kinds(change_rows(caps)), [('02', '优惠结束', '满200减20'), ('02', '新优惠', '17元红包')])
        # 修复前入库的红包带剩余时间，剩余时间不同还是同一个优惠
        self.assertEqual(change_rows([caps[1], run(3, promos=[promo('17元红包20:05')])]), [])
        old = run(2, promos=[promo('17元红包')])
        old['dwd_item_capture'][0]['parser_version'] = 2
        self.assertEqual(change_rows([caps[0], old]), [])

    def test_cover_compared_with_last_known_cover(self):
        g = lambda sha, st='ok': [image('gallery', 1, sha, status=st), image('gallery', 2, 'z')]
        caps = [run(1, images=g('a')), run(2, images=g('a', 'failed')), run(3, images=g('b'))]
        self.assertEqual(kinds(change_rows(caps)), [('03', '换主图', 'cover'), ('03', '换图', 'gallery')])

    def test_props_compared_with_last_delivered(self):
        caps = [run(1, props={'功效': '保湿'}), run(2), run(3, props={'功效': '美白', '净含量': '30ml'}),
                run(4, props={'净含量': '30ml', '功效': '美白'})]  # 只换顺序不算
        self.assertEqual(kinds(change_rows(caps)), [('03', '参数变化', '净含量'), ('03', '参数变化', '功效')])

    def test_belt_end_change(self):
        caps = [run(1), run(2, belt_end='2026-12-12T16:00:00Z')]
        e = change_rows(caps)[0]
        self.assertEqual((e['change_type'], e['before_value'], e['after_value']),
                         ('横幅结束时间', None, '2026-12-12T16:00:00Z'))


class OtherRows(unittest.TestCase):
    def test_reviewed_mechanisms_replace_model_output(self):
        vision = {'h1': {'model': 'm', 'output': {'mechanisms': [{'type': '买赠'}, {'type': '加量'}]}},
                  'h2': {'model': 'm', 'output': {'mechanisms': [{'type': '优惠券'}]}}}
        rows = mechanism_rows(vision, {'h1': {'verdict': 'ok', 'mechs': [{'type': '会员优惠'}]}})
        self.assertEqual([(r['sha256'], r['source'], r['mech_type']) for r in rows],
                         [('h1', '人工审核', '会员优惠'), ('h2', '模型', '优惠券')])

    def test_campaign_products_from_links_and_ranking(self):
        camp = {'id': 'c1', 'name': '双12', 'brand': 'OLAY', 'start': '2026-12-10', 'end': '2026-12-12',
                'phases': [], 'shops': [{'url': 'https://x.tmall.com', 'keyword': '精华', 'top': 5}],
                'links': [{'product_id': '100', 'url': 'https://detail.tmall.com/item.htm?id=100'}],
                'members': {'200': {'shop': 'x.tmall.com|精华', 'first': '2026-12-03', 'best': 2}},
                'excluded': ['200']}
        watch = [{'watch_id': 'w001', 'product_id': '100', 'source_url': 'u', 'shop_hint': '', 'category_hint': ''}]
        rows = config_rows(watch, {'w001'}, {'w001': {'group': '竞品A', 'main_sku': 's1'}}, [camp])
        self.assertEqual([(r['product_id'], r['source'], r['excluded']) for r in rows['dim_campaign_product']],
                         [('100', '指定商品', False), ('200', '店铺榜单', True)])
        w = rows['dim_watch_item'][0]
        self.assertEqual((w['paused'], w['group_name'], w['main_sku_id'], w['shop_hint']), (True, '竞品A', 's1', None))


if __name__ == '__main__':
    unittest.main()

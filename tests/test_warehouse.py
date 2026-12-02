"""入库拆行的测试：采集记录拆成DWD各表的行、活动配置拆成维度行。不连数据库。"""
import unittest

from collector.warehouse import capture_rows, config_rows, mechanism_rows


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
        self.assertEqual({r['role']: r['image_count'] for r in rows['dwd_image_set']}, {'sku': 2, 'gallery': 1})

    def test_no_image_set_fingerprint_when_a_download_failed(self):
        imgs = [image('gallery', 1, 'a'), image('gallery', 2, 'b', status='failed'), image('detail', 1, 'c')]
        rows = capture_rows(record(images=imgs), None)
        self.assertEqual([r['role'] for r in rows['dwd_image_set']], ['detail'])
        self.assertIsNone(rows['dwd_image_occurrence'][1]['sha256'])
        self.assertEqual([r['sha256'] for r in rows['dim_image']], ['a', 'c'])

    def test_image_set_fingerprint_changes_with_order(self):
        a = capture_rows(record(images=[image('gallery', 1, 'a'), image('gallery', 2, 'b')]), None)
        b = capture_rows(record(images=[image('gallery', 1, 'b'), image('gallery', 2, 'a')]), None)
        self.assertNotEqual(a['dwd_image_set'][0]['fingerprint'], b['dwd_image_set'][0]['fingerprint'])

    def test_failed_capture_keeps_status_row_only(self):
        rows = capture_rows(record(status='login_required', with_obs=False), None)
        self.assertEqual(rows['dwd_item_capture'][0]['status'], 'login_required')
        self.assertEqual(sum(len(v) for v in rows.values()), 1)

    def test_coupon_rows_and_props(self):
        rows = capture_rows(record(), None)
        self.assertEqual([(r['row_label'], r['item_text']) for r in rows['dwd_coupon_row']], [('已享受', '官方立减15%')])
        self.assertEqual(rows['dwd_product_prop'][0]['prop_value'], '保湿')
        self.assertEqual(rows['dwd_item_capture'][0]['parser_version'], 3)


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

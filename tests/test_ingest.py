"""Chrome扩展上传接口的测试：只走collector.ingest的公开入口（sign/verify、Ingest的watchlist/item/finish）。"""
import base64
import json
import tempfile
import unittest
from pathlib import Path

from collector.ingest import Ingest, sign, verify

KEY = b'k' * 32
ROWS = [{'watch_id': 'w001', 'product_id': '100', 'source_url': 'https://detail.tmall.com/item.htm?id=100'},
        {'watch_id': 'w002', 'product_id': '200', 'source_url': 'https://detail.tmall.com/item.htm?id=200'},
        {'watch_id': 'w003', 'product_id': '300', 'source_url': 'https://detail.tmall.com/item.htm?id=300'}]
JPEG = b'\xff\xd8\xff\xe0' + b'0' * 100
RUN = '20261114T123000Z'


def res():
    """最小的首屏数据：一个规格、一张主图。"""
    return {'item': {'itemId': '100'},
            'componentsVO': {'titleVO': {'title': {'title': '测试商品'}},
                             'priceVO': {'price': {'priceTitle': '优惠前', 'priceMoney': '44800', 'priceText': '448'},
                                         'extraPrice': {'priceTitle': '平台加补后', 'priceMoney': '35500', 'priceText': '355'}},
                             'headImageVO': {'images': ['https://img.alicdn.com/imgextra/a.jpg']}},
            'skuBase': {'props': [], 'skus': []},
            'skuCore': {'sku2info': {'0': {'price': {'priceMoney': '44800', 'priceText': '448'},
                                           'subPrice': {'priceTitle': '平台加补后', 'priceMoney': '35500', 'priceText': '355'}}}},
            'seller': {'shopName': '测试店'}}


def fake_archive(occ, root):
    return dict(occ, status='ok', sha256='a' * 64, server_relative_path='images/aa/' + 'a' * 64 + '.jpg')


class SignatureTest(unittest.TestCase):
    def test_valid_signature_passes(self):
        body = b'{"x":1}'
        h = {'X-Ts': '1000', 'X-Sig': sign(KEY, '1000', 'POST', '/api/ingest/item', body)}
        verify(KEY, h, 'POST', '/api/ingest/item', body, now=1100, seen=set())

    def test_tampered_body_rejected(self):
        h = {'X-Ts': '1000', 'X-Sig': sign(KEY, '1000', 'POST', '/api/ingest/item', b'{"x":1}')}
        with self.assertRaises(PermissionError):
            verify(KEY, h, 'POST', '/api/ingest/item', b'{"x":2}', now=1100, seen=set())

    def test_stale_and_replayed_rejected(self):
        body = b'{}'
        h = {'X-Ts': '1000', 'X-Sig': sign(KEY, '1000', 'POST', '/api/ingest/item', body)}
        with self.assertRaises(PermissionError):
            verify(KEY, h, 'POST', '/api/ingest/item', body, now=1000 + 301, seen=set())
        seen = set()
        verify(KEY, h, 'POST', '/api/ingest/item', body, now=1001, seen=seen)
        with self.assertRaises(PermissionError):
            verify(KEY, h, 'POST', '/api/ingest/item', body, now=1002, seen=seen)

    def test_missing_headers_rejected(self):
        with self.assertRaises(PermissionError):
            verify(KEY, {}, 'GET', '/api/ingest/watchlist', b'', now=1000, seen=set())


class IngestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.after = []
        self.ing = Ingest(self.root, lambda: ROWS, archive=fake_archive, after=lambda run_id: self.after.append(run_id))

    def tearDown(self):
        self.tmp.cleanup()

    def ok_item(self, **kw):
        p = {'run_id': RUN, 'watch_id': 'w001', 'status': 'ok', 'login_state': 'page_shows_logged_in',
             'res': res(), 'desc_text': '', 'desc_source': 'dom', 'body_head': '平台加补后 ￥ 355 起',
             'coupon_rows': [{'label': '已享受', 'items': ['满200减25']}],
             'screenshot': base64.b64encode(JPEG).decode(), 'page_seconds': 6.5}
        p.update(kw)
        return p

    def test_numeric_fen_and_private_components(self):
        page = res()
        page['skuBase']['skus'] = [{'skuId': 's'}]
        page['skuCore'] = {'sku2info': {'s': {'subPrice': {'priceMoney': 35500}}}}
        page['componentsVO']['nested'] = [{'getAddressList': ['private'], 'deliveryVO': 'private',
                                           'headAtmosphereBeltVO': 'private', 'ok': 1}]
        self.ing.item(self.ok_item(res=page))
        d = self.root / 'full' / RUN / 'w001'
        self.assertEqual(json.loads((d / 'components.json').read_text())['nested'], [{'ok': 1}])
        self.assertEqual(json.loads((d / 'observation.json').read_text())['observation']['skus'][0]['sub_price']['fen'], 35500)

    def test_watchlist_only_returns_link_fields(self):
        self.assertEqual(self.ing.watchlist(), ROWS)

    def test_ok_item_writes_observation_and_screenshot(self):
        out = self.ing.item(self.ok_item())
        self.assertEqual(out['status'], 'complete')
        d = self.root / 'full' / RUN / 'w001'
        rec = json.loads((d / 'observation.json').read_text())
        self.assertEqual((rec['status'], rec['login_state'], rec['collector']), ('complete', 'page_shows_logged_in', 'chrome_extension'))
        self.assertEqual(rec['observation']['parser_version'], 3)
        self.assertEqual(rec['observation']['detail_source'], 'dom')
        self.assertIn('满200减25', [p['text'] for p in rec['observation']['promos']])
        self.assertEqual((d / 'first-screen.jpg').read_bytes(), JPEG)
        self.assertNotIn('body_head', json.dumps(rec, ensure_ascii=False))

    def test_ok_item_keeps_first_screen_components_for_coupon_check(self):
        page = res()
        page['componentsVO'] = {'extensionInfoVO': {'infos': [{'type': 'DAILY_COUPON', 'items': [{'text': ['满200减25']}]}]}}
        self.ing.item(self.ok_item(res=page))
        saved = json.loads((self.root / 'full' / RUN / 'w001' / 'components.json').read_text())
        self.assertEqual(saved, page['componentsVO'])

    def test_ok_item_keeps_detail_page_props_in_page_order(self):
        page = res()
        page['componentsVO']['extensionInfoVO'] = {'infos': [
            {'type': 'GUARANTEE', 'title': '保障', 'items': [{'title': '保障', 'text': ['假一赔四']}]},
            {'type': 'BASE_PROPS', 'title': '参数', 'items': [{'title': '核心功效', 'text': ['保湿 抗皱']},
                                                            {'title': '原料成分', 'text': ['胜肽']}]}]}
        self.ing.item(self.ok_item(res=page))
        rec = json.loads((self.root / 'full' / RUN / 'w001' / 'observation.json').read_text())
        self.assertEqual(rec['observation']['props'], [{'title': '核心功效', 'value': '保湿 抗皱'},
                                                       {'title': '原料成分', 'value': '胜肽'}])

    def test_countdown_copy_of_coupon_not_stored_as_separate_promo(self):
        self.ing.item(self.ok_item(coupon_rows=[{'label': '已享受', 'items': ['超级立减68元', '17元红包', '17元红包21:38']}]))
        rec = json.loads((self.root / 'full' / RUN / 'w001' / 'observation.json').read_text())
        texts = [p['text'] for p in rec['observation']['promos']]
        self.assertIn('17元红包', texts)
        self.assertNotIn('17元红包21:38', texts)

    def test_countdown_only_coupon_stored_without_remaining_time(self):
        # 11-20 20:30那轮：页面上只有「17元红包28:06」，没有不带倒计时的那条
        self.ing.item(self.ok_item(coupon_rows=[{'label': '已享受', 'items': ['超级立减73元', '17元红包28:06', '送赠品']}]))
        rec = json.loads((self.root / 'full' / RUN / 'w001' / 'observation.json').read_text())
        self.assertEqual(rec['observation']['page_coupon_rows'][0]['items'], ['超级立减73元', '17元红包', '送赠品'])
        texts = [p['text'] for p in rec['observation']['promos']]
        self.assertIn('17元红包', texts)
        self.assertNotIn('17元红包28:06', texts)

    def test_ok_without_confirmed_login_is_not_stored_as_observation(self):
        out = self.ing.item(self.ok_item(login_state='unknown'))
        self.assertEqual(out['status'], 'login_unconfirmed')
        rec = json.loads((self.root / 'full' / RUN / 'w001' / 'observation.json').read_text())
        self.assertNotIn('observation', rec)

    def test_gate_item_recorded_without_data(self):
        out = self.ing.item({'run_id': RUN, 'watch_id': 'w002', 'status': 'verification_required', 'login_state': 'unknown'})
        self.assertEqual(out['status'], 'verification_required')
        rec = json.loads((self.root / 'full' / RUN / 'w002' / 'observation.json').read_text())
        self.assertEqual(rec['status'], 'verification_required')
        self.assertFalse((self.root / 'full' / RUN / 'w002' / 'first-screen.jpg').exists())

    def test_verification_item_keeps_screen_and_note_as_evidence(self):
        # 判成需要验证时留下当时的窗口截图和判定依据，事后能核对是真滑块还是误判
        note = '页面文字「请拖动下方滑块」在div.baxia 0,0 400x300'
        self.ing.item({'run_id': RUN, 'watch_id': 'w002', 'status': 'verification_required', 'login_state': 'unknown',
                       'screenshot': base64.b64encode(JPEG).decode(), 'verify_note': note + 'x' * 2000})
        d = self.root / 'full' / RUN / 'w002'
        rec = json.loads((d / 'observation.json').read_text())
        self.assertEqual((d / 'verify-screen.jpg').read_bytes(), JPEG)
        self.assertEqual(rec['verify_screenshot'], 'verify-screen.jpg')
        self.assertTrue(rec['verify_note'].startswith(note))
        self.assertLessEqual(len(rec['verify_note']), 800)
        self.assertFalse((d / 'first-screen.jpg').exists())

    def test_rejects_page_data_of_another_product(self):
        with self.assertRaises(ValueError):
            self.ing.item(self.ok_item(watch_id='w002'))  # 首屏数据是商品100，要采的是200
        self.assertFalse((self.root / 'full' / RUN / 'w002').exists())

    def test_rejects_unknown_product_bad_run_duplicate_and_bad_screenshot(self):
        with self.assertRaises(ValueError):
            self.ing.item(self.ok_item(watch_id='w999'))
        with self.assertRaises(ValueError):
            self.ing.item(self.ok_item(run_id='../x'))
        with self.assertRaises(ValueError):
            self.ing.item(self.ok_item(status='hacked'))
        with self.assertRaises(ValueError):
            self.ing.item(self.ok_item(screenshot=base64.b64encode(b'<html>').decode()))
        self.ing.item(self.ok_item())
        with self.assertRaises(ValueError):
            self.ing.item(self.ok_item())

    def test_finish_writes_batch_once_and_triggers_followup(self):
        self.ing.item(self.ok_item())
        self.ing.item({'run_id': RUN, 'watch_id': 'w002', 'status': 'login_required', 'login_state': 'unknown'})
        out = self.ing.finish({'run_id': RUN, 'stopped': 'login_required',
                               'products': [{'watch_id': 'w001'}, {'watch_id': 'w002'}, {'watch_id': 'w003', 'status': 'skipped_batch_stopped'}]})
        b = json.loads((self.root / 'full' / RUN / 'batch.json').read_text())
        self.assertEqual(b['source'], 'chrome_extension')
        self.assertEqual(b['stopped'], 'login_required')
        self.assertEqual([p['status'] for p in b['products']], ['complete', 'login_required', 'skipped_batch_stopped'])
        self.assertEqual(out['products'], 3)
        self.assertEqual(self.after, [RUN])
        with self.assertRaises(ValueError):
            self.ing.finish({'run_id': RUN, 'products': []})

    def test_finish_records_round_interrupted_by_computer_sleep(self):
        self.ing.item(self.ok_item())
        self.ing.finish({'run_id': RUN, 'stopped': 'interrupted',
                         'products': [{'watch_id': 'w001'}, {'watch_id': 'w002'}, {'watch_id': 'w003'}]})
        b = json.loads((self.root / 'full' / RUN / 'batch.json').read_text())
        self.assertEqual(b['stopped'], 'interrupted')
        self.assertEqual([p['status'] for p in b['products']], ['complete', 'skipped_batch_stopped', 'skipped_batch_stopped'])

    def test_finish_records_which_computer_collected(self):
        self.ing.finish({'run_id': RUN, 'agent': 'server', 'products': []})
        self.assertEqual(json.loads((self.root / 'full' / RUN / 'batch.json').read_text())['agent'], 'server')
        run2 = '20261114T130000Z'
        self.ing.finish({'run_id': run2, 'agent': '../x', 'products': []})
        self.assertIsNone(json.loads((self.root / 'full' / run2 / 'batch.json').read_text())['agent'])

    def test_finish_does_not_trust_client_status_for_uploaded_items(self):
        self.ing.item({'run_id': RUN, 'watch_id': 'w002', 'status': 'login_required', 'login_state': 'unknown'})
        self.ing.finish({'run_id': RUN, 'products': [{'watch_id': 'w002', 'status': 'complete'}]})
        b = json.loads((self.root / 'full' / RUN / 'batch.json').read_text())
        self.assertEqual(b['products'][0]['status'], 'login_required')

    def test_shared_sku_image_url_downloaded_once_per_capture(self):
        calls = []

        def counting_archive(occ, root):
            calls.append(occ['source_url'])
            return fake_archive(occ, root)

        ing = Ingest(self.root, lambda: ROWS, archive=counting_archive)
        page = res()
        page['componentsVO']['headImageVO'] = {'images': ['https://img.alicdn.com/imgextra/a.jpg']}
        page['skuBase'] = {
            'props': [{'pid': '1', 'values': [{'vid': '10', 'name': '白色', 'image': 'https://img.alicdn.com/imgextra/a.jpg_q50.jpg_.webp'}]},
                      {'pid': '2', 'values': [{'vid': '20', 'name': 'S'}, {'vid': '21', 'name': 'M'}]}],
            'skus': [{'skuId': 's1', 'propPath': '1:10;2:20'}, {'skuId': 's2', 'propPath': '1:10;2:21'}],
        }
        ing.item(self.ok_item(res=page))
        self.assertEqual(len(calls), 1)
        imgs = json.loads((self.root / 'full' / RUN / 'w001' / 'observation.json').read_text())['observation']['images']
        self.assertEqual([(i['role'], i['sku_id']) for i in imgs], [('sku', 's1'), ('sku', 's2'), ('gallery', None)])


if __name__ == '__main__':
    unittest.main()

import io
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook

from collector import web


class WebRecapTest(unittest.TestCase):
    def test_past_campaign_uses_retired_sku_and_its_own_last_run(self):
        caps, skus = [], []
        for i, (sku, price) in enumerate([('a', 30000), ('a', None), ('b', 1000)], 1):
            key = dict(run_id=str(i), watch_id='w001')
            caps.append(dict(**key, observed_at=datetime(2026, 11, i), title='测试', shop_name='店铺', shop_id='1',
                             parser_version=3, screenshot_path=None, belt_end=None, props_json=None,
                             promos_json='[]', cover_sha256=None))
            skus.append(dict(**key, sku_id=sku, sku_name=sku, price_fen=40000, sub_price_fen=price,
                             sub_price_label='平台加补后', stock_text=None))
        camp = dict(id='c1', name='测试', start='2026-11-01', end='2026-11-02',
                    links=[dict(product_id='1')], members={}, excluded=[])
        watch = [dict(watch_id='w001', product_id='1', source_url='url')]
        with tempfile.TemporaryDirectory() as d, patch.object(web, 'FULL', Path(d)), \
                patch.object(web, 'CAMPAIGNS', Path(d) / 'campaigns.json'), \
                patch.object(web, 'read_watchlist', return_value=watch), \
                patch.object(web, 'load_db', return_value=(caps, skus, [], [])):
            web.CAMPAIGNS.write_text(json.dumps([camp]))
            st = web.build_state()
        self.assertEqual([s['id'] for s in st['products'][0]['skus']], ['b'])
        row = st['recaps']['c1']['rows'][0]
        self.assertEqual((row['rep']['id'], row['low']['price'], row['now']), ('a', 300, None))
        with patch.object(web, 'state', return_value=st):
            sheet = load_workbook(io.BytesIO(web.export_recap('c1', None))).active
            self.assertEqual([sheet[k+'3'].value for k in 'GLRSTV'], [300, None, '2026-11-02 08:00', 1, 2, '平台加补后'])
            self.assertEqual(load_workbook(io.BytesIO(web.export_xlsx())).active['H2'].value, 10)
            with self.assertRaises(web.CampaignNotFound):
                web.export_recap('deleted', None)

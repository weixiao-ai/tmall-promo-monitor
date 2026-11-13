import json
import unittest

from collector.extract import extract, original_image_url, parse_response, result_code, skeleton
from collector.vision import price, validate_output


class ExtractionTests(unittest.TestCase):
    def test_jsonp_parsed_without_executing_code(self):
        self.assertEqual(parse_response('callback_7({"data":{}});'), {'data':{}})
        for body in ('evil(); callback({});', 'alert(1)', '[1,2]'):
            with self.assertRaises((ValueError,json.JSONDecodeError)):
                parse_response(body)

    def test_only_allowlisted_prices_survive(self):
        source={'ret':['SUCCESS::调用成功'],'data':{'buyer':{'address':'PRIVATE_ADDRESS'},
            'skuCore':{'sku2info':{'0':{'price':{'priceMoney':'1'}},'123':{
                'buyExParams':{'secret':'PRIVATE_TOKEN'},'price':{'priceMoney':'85100','priceText':'851','priceTitle':'优惠前'},
                'subPrice':{'priceMoney':'68888','priceTitle':'补贴后'},'address':'PRIVATE_ADDRESS'}}}}}
        out=extract(source)
        self.assertEqual(list(out['sku_prices']),['123'])
        self.assertEqual(out['sku_prices']['123']['subPrice']['priceMoney'],'68888')
        self.assertNotIn('PRIVATE_', json.dumps(out))

    def test_structure_contains_no_scalar_values_or_dynamic_ids(self):
        out=skeleton({'data':{'123456789':{'address':'PRIVATE_ADDRESS','n':85100}},'ret':['SUCCESS']})
        text=json.dumps(out)
        for forbidden in ('123456789','PRIVATE_ADDRESS','85100','SUCCESS'):
            self.assertNotIn(forbidden,text)
        self.assertIn('<dynamic-key>',text)

    def test_coupon_scope_is_not_copied_to_every_sku(self):
        source={'data':{'componentsVO':{'extensionInfoVO':{'infos':[
            {'type':'DAILY_COUPON','items':[{'text':['满480减60']}]},
            {'type':'ADDRESS','items':[{'text':['PRIVATE_ADDRESS']}]}]}}}}
        out=extract(source,'123')
        self.assertEqual(out['promo_text'],[{'text':'满480减60','sku_id':'123','scope':'selected_view',
            'state':'unknown','included_in_displayed_price':'unknown'}])
        self.assertEqual(extract(source)['promo_text'][0]['scope'],'unresolved')

    def test_sensitive_values_are_dropped(self):
        source={'data':{'componentsVO':{'titleVO':{'title':'PRIVATE_NAME product'}}}}
        self.assertNotIn('PRIVATE_NAME',json.dumps(extract(source,forbidden=['PRIVATE_NAME'])))

    def test_only_known_image_suffix_is_removed(self):
        self.assertEqual(original_image_url('https://gw.alicdn.com/a.jpg_400x400q90.jpg_.webp'),
                         'https://gw.alicdn.com/a.jpg')
        self.assertEqual(original_image_url('https://gw.alicdn.com/a_b.webp'),
                         'https://gw.alicdn.com/a_b.webp')
        for bad in ('https://other.example/a.jpg','file:///a.jpg','https://u:p@gw.alicdn.com/a.jpg'):
            with self.assertRaises(ValueError): original_image_url(bad)

    def test_invalid_price_is_not_zero(self):
        out=extract({'data':{'skuCore':{'sku2info':{'123':{'price':{'priceMoney':'ask seller'}}}}}})
        self.assertNotIn('price',out['sku_prices']['123'])

    def test_error_messages_never_become_returned_codes(self):
        for ret, expected in [('FAIL_SYS_USER_VALIDATE::PRIVATE_URL','VERIFICATION_REQUIRED'),
                              ('FAIL_SYS_SESSION_EXPIRED::PRIVATE_NAME','LOGIN_REQUIRED'),
                              ('FAIL_SYS_TOKEN_EXOIRED::PRIVATE_TOKEN','TOKEN_ERROR')]:
            self.assertEqual(result_code({'ret':[ret]}),expected)

    def test_head_images_are_not_claimed_as_all_sku_images(self):
        source={'data':{'componentsVO':{'headImageVO':{'images':['https://gw.alicdn.com/a.jpg']}}}}
        out=extract(source,'123')
        self.assertEqual(out['images'][0]['role'],'head_images_unmapped')
        self.assertEqual(out['images'][0]['scope'],'selected_view_unverified')

    def test_vision_missing_uncertainty_list_is_not_silent_success(self):
        with self.assertRaises(ValueError):
            validate_output({'raw_text':['买3享6件正装量'],'mechanisms':[]})

    def test_vision_unknown_fields_remain_null(self):
        obj={'raw_text':[],'mechanisms':[{'type':'其他','evidence_text':'看不清',
            'amount_yuan':None,'threshold_yuan':None,'quantity':None,'gifts':[],
            'applicable_spec':None,'conditions':[]}],'uncertainties':['文字模糊']}
        self.assertIsNone(validate_output(obj)['mechanisms'][0]['amount_yuan'])

    def test_standard_cost_is_calculated_from_actual_usage(self):
        self.assertEqual(price({'prompt_tokens':28,'completion_tokens':1},'qwen3.8-flash'),'0.0000251')
        self.assertIsNone(price({},'qwen3.8-flash'))


if __name__=='__main__':
    unittest.main()

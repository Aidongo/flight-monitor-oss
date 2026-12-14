"""International grain, local times, tax/currency and unsupported-channel gates."""
import copy
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from monitor.jipiao_codec import extract_detail_candidates, valid_live_quote, local_datetime
from monitor.jipiao_provider import JiPiaoProvider
from monitor.jipiao_bridge import fetch
from monitor.model import normalize_config, make_jobs

REQUEST={"provider":"ctrip","origin":"XMN","destination":"SIN","date":"2040-02-07","adults":1,"cabin":"economy","currency":"CNY"}


def projection(connection=False):
    segs=[{"origin_airport":"XMN","destination_airport":"BKK" if connection else "SIN","flight_no":"TG611" if connection else "MF851",
           "departure":"2040-02-07T09:25+08:00","arrival":"2040-02-07T12:15+07:00" if connection else "2040-02-07T14:00+08:00","transport":"flight"}]
    if connection:segs.append({"origin_airport":"BKK","destination_airport":"SIN","flight_no":"TG403","departure":"2040-02-08T07:45+07:00","arrival":"2040-02-08T11:15+08:00","transport":"flight"})
    c={"platform":"ctrip","from_city":"XMN","to_city":"SIN","depart_date":"2040-02-07","departure":segs[0]['departure'],"arrival":segs[-1]['arrival'],
       "flight_no":"/".join(s['flight_no'] for s in segs),"airline":"示例航司","segments":segs,"transfer_count":1 if connection else 0,
       "stopover_count":0,"is_direct":not connection,"itinerary_type":"connecting" if connection else "nonstop","market":"international",
       "transfer_city_name":"曼谷" if connection else None,"policies":[{"cabin":"economy","available":True,"price":1900,"currency":"CNY",
          "tax_included":True,"currency_evidence":"source_policy_currency","price_scope":"itinerary_list_price"}]}
    card={"times":['09:25','11:15' if connection else '14:00'],"currency_symbol":"¥","price_minor":190000,
          "displayed_prices_minor":[190000],"flight_numbers":[],"itinerary_type":c['itinerary_type'],
          "arrival_day_offset":1 if connection else 0,"transfer_label":"中转 曼谷" if connection else ''}
    return {"candidates":[c],"rendered_cards":[card]}


class InternationalTests(unittest.TestCase):
    def test_full_city_with_truncated_country_label_is_matched_without_guessing_price(self):
        data = projection(True)
        data['candidates'][0]['transfer_city_name'] = '曼谷(泰国)'
        data['rendered_cards'][0]['transfer_label'] = '中转\n曼谷(泰...1h40m'
        quotes, diag = extract_detail_candidates(data, REQUEST, datetime.now(timezone.utc).isoformat())
        self.assertEqual(len(quotes), 1)
        data['rendered_cards'][0]['transfer_label'] = '中转\n曼...1h40m'
        self.assertEqual(extract_detail_candidates(data, REQUEST, datetime.now(timezone.utc).isoformat())[0], [])
        data['rendered_cards'][0]['transfer_label'] = '中转\n悉尼(澳...1h40m'
        self.assertEqual(extract_detail_candidates(data, REQUEST, datetime.now(timezone.utc).isoformat())[0], [])
        data['rendered_cards'][0]['transfer_label'] = '中转\n曼谷(泰...1h40m'
        data['rendered_cards'][0]['price_minor'] = 100000
        data['rendered_cards'][0]['displayed_prices_minor'] = [100000]
        self.assertEqual(extract_detail_candidates(data, REQUEST, datetime.now(timezone.utc).isoformat())[0], [])

    def test_country_truncation_does_not_relax_date_airport_or_cross_day_validation(self):
        now = datetime.now(timezone.utc)
        data = projection(True)
        data['candidates'][0]['transfer_city_name'] = '曼谷(泰国)'
        data['rendered_cards'][0]['transfer_label'] = '中转\n曼谷(泰...1h40m'
        quote = extract_detail_candidates(data, REQUEST, now.isoformat())[0][0]
        self.assertTrue(valid_live_quote(quote, REQUEST, 'verified', now-timedelta(seconds=1), now+timedelta(seconds=1)))
        changed = copy.deepcopy(quote)
        changed['segments'][0]['destination_airport'] = 'HKG'
        changed['segments'][1]['origin_airport'] = 'HKG'
        self.assertFalse(valid_live_quote(changed, REQUEST, 'verified', now-timedelta(seconds=1), now+timedelta(seconds=1)))
        for request in ({**REQUEST, 'date': '2040-02-08'}, {**REQUEST, 'destination': 'HKG'}):
            self.assertFalse(valid_live_quote(quote, request, 'verified', now-timedelta(seconds=1), now+timedelta(seconds=1)))
        data['rendered_cards'][0]['arrival_day_offset'] = 0
        self.assertEqual(extract_detail_candidates(data, REQUEST, now.isoformat())[0], [])

    def test_country_aliases_do_not_disambiguate_same_time_connecting_candidates(self):
        data = projection(True)
        data['candidates'][0]['transfer_city_name'] = '曼谷(泰国)'
        duplicate = copy.deepcopy(data['candidates'][0])
        duplicate['transfer_city_name'] = '曼谷'
        duplicate['flight_no'] = 'TG612/TG403'
        duplicate['segments'][0]['flight_no'] = 'TG612'
        data['candidates'].append(duplicate)
        data['rendered_cards'][0]['transfer_label'] = '中转\n曼谷(泰...1h40m'
        quotes, diag = extract_detail_candidates(data, REQUEST, datetime.now(timezone.utc).isoformat())
        self.assertEqual(quotes, [])
        self.assertEqual(diag['unverified_counts'], {'ambiguous_itinerary': 2})

    def test_direct_and_whole_connection_quote_are_validated(self):
        now=datetime.now(timezone.utc)
        for connection in (False,True):
            quotes,diag=extract_detail_candidates(projection(connection),REQUEST,now.isoformat())
            self.assertEqual(len(quotes),1)
            self.assertEqual(quotes[0]['departure_timezone'],'Asia/Shanghai')
            self.assertEqual(quotes[0]['arrival_timezone'],'Asia/Singapore')
            self.assertEqual(quotes[0]['stops'],int(connection))
            self.assertTrue(quotes[0]['tax_included'])
            self.assertTrue(valid_live_quote(quotes[0],REQUEST,'verified',now-timedelta(seconds=1),now+timedelta(seconds=1)))

    def test_foreign_currency_missing_tax_or_component_price_rejected(self):
        for field,value in (('currency','SGD'),('tax_included',None),('price_scope','policy_component_unverified')):
            data=projection();data['candidates'][0]['policies'][0][field]=value
            self.assertEqual(extract_detail_candidates(data,REQUEST,datetime.now(timezone.utc).isoformat())[0],[])

    def test_same_time_and_price_cannot_identify_two_different_direct_flights(self):
        data=projection();other=copy.deepcopy(data['candidates'][0]);other['flight_no']='MF852';other['segments'][0]['flight_no']='MF852'
        data['candidates'].append(other)
        quotes,diag=extract_detail_candidates(data,REQUEST,datetime.now(timezone.utc).isoformat())
        self.assertEqual(quotes,[])
        self.assertEqual(diag['unverified_counts'],{'ambiguous_itinerary':2})

    def test_host_rejects_direct_segment_mismatching_the_quote(self):
        now=datetime.now(timezone.utc)
        q=extract_detail_candidates(projection(),REQUEST,now.isoformat())[0][0]
        for field,value in (('origin_airport','FOC'),('flight_no','MF852'),('arrival','2040-02-07T15:00+08:00')):
            broken=copy.deepcopy(q);broken['segments'][0][field]=value
            self.assertFalse(valid_live_quote(broken,REQUEST,'verified',now-timedelta(seconds=1),now+timedelta(seconds=1)))

    def test_cross_day_card_and_unknown_or_wrong_timezone_rejected(self):
        data=projection(True);data['rendered_cards'][0]['arrival_day_offset']=0
        self.assertEqual(extract_detail_candidates(data,REQUEST,datetime.now(timezone.utc).isoformat())[0],[])
        with self.assertRaises(ValueError):local_datetime('2040-02-07T12:15+08:00','BKK')
        with self.assertRaises(ValueError):local_datetime('2040-02-07T12:15','ZZZ')

    def test_host_rejects_wrong_local_timezone_login_and_stale_quotes(self):
        now=datetime.now(timezone.utc)
        q=extract_detail_candidates(projection(),REQUEST,now.isoformat())[0][0]
        for field,value in (('arrival_timezone','Asia/Shanghai'),('source_currency','SGD'),('fetched_at',(now-timedelta(hours=1)).isoformat()),('session_status','unknown')):
            broken=copy.deepcopy(q);broken[field]=value
            self.assertFalse(valid_live_quote(broken,REQUEST,'verified',now-timedelta(seconds=1),now+timedelta(seconds=1)))

    def test_verified_pairs_supported_other_international_routes_not_implied(self):
        for origins,destinations,supported in ((['厦门','福州'],['新加坡'],True),(['新加坡'],['厦门','福州'],True),(['深圳'],['新加坡'],False)):
            cfg=normalize_config({'data_source':'jipiao','legs':[{'origins':origins,'destinations':destinations,'date':'2040-02-07','stops':[0,1]}]})
            for job in make_jobs(cfg,include_expired=True):self.assertEqual(JiPiaoProvider.unsupported_reason(job) is None,supported)

    def test_unverified_tongcheng_international_never_opens_or_prices(self):
        import sys,types
        from pathlib import Path
        module=types.ModuleType('crawlers');module.REGISTRY={'tongcheng':type('Crawler',(),{})}
        with tempfile.TemporaryDirectory() as temp,patch.dict(sys.modules,{'crawlers':module}),patch('monitor.jipiao_bridge.os.chdir'):
            r=fetch(Path(temp),{**REQUEST,'provider':'tongcheng'})
        self.assertEqual(r['status'],'unsupported')
        self.assertEqual(r['flights'],[])
        self.assertEqual(r['session_checks'],[])
        self.assertIn('页面展示价校验',r['errors'][0])


if __name__=='__main__':unittest.main()

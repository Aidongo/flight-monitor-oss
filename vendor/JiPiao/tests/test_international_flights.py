import copy
import json
import unittest

from core.flight_details import parse_captured
from core.international_flights import ctrip_candidates, tongcheng_candidates
from crawlers.ctrip import CtripCrawler


def response():
    return {"ResponseStatus":{"Ack":"Success"},"rst":1,"condition":{"citylst":[{"city":"XMN"},{"city":"SIN"}]},
            "extinfo":[{"extype":1001,"extval":"2027-02-07"}],"clst":[],"segs":[
                {"flgs":[{"basinfo":{"flgno":"MF851","aircode":"MF"},"dportinfo":{"aport":"XMN","city":"XMN"},
                           "aportinfo":{"aport":"SIN","city":"SIN"},"dateinfo":{"ddate":"20270207092500","adate":"20270207140000","jtime":275},
                           "isstop":False,"fsitem":[]}],"policys":[{"grades":[{"flgno":"MF851","classgrade":0}],"quantity":3,"currency":"RMB",
                                                                     "prices":[{"psgtype":1,"price":1500,"fuel":0,"tax":400}],"polid":"opaque-fare-token"}]}]}


class InternationalTests(unittest.TestCase):
    def test_new_route_probe_is_exact_and_keeps_static_support_unverified(self):
        import logging
        from urllib.parse import parse_qs, urlparse
        crawler = CtripCrawler({'route_validation_request': {'origin': 'HKG', 'destination': 'CHC', 'date': '2027-04-28'}}, logging.getLogger('offline-test'))
        self.assertFalse(crawler.supports_route('HKG', 'CHC'))
        query = parse_qs(urlparse(crawler.search_url('HKG', 'CHC', '2027-04-28')).query)
        self.assertEqual(query['dcity'], ['HKG'])
        self.assertNotIn('disic', query)
        self.assertNotIn('aisic', query)
        for origin, destination, date in (('CHC', 'HKG', '2027-04-28'), ('HKG', 'CHC', '2027-04-29')):
            with self.assertRaises(ValueError):
                crawler.search_url(origin, destination, date)

    def test_new_zealand_airport_offsets_follow_season_not_fixed_plus_thirteen(self):
        from core.international_flights import local_time
        self.assertEqual(local_time('2027-02-07T09:00', 'ZQN').utcoffset().total_seconds(), 13*3600)
        self.assertEqual(local_time('2027-05-04T09:00', 'ZQN').utcoffset().total_seconds(), 12*3600)
        self.assertIsNone(local_time('2027-05-04T09:00', 'ZZZ'))

    def test_only_verified_routes_use_international_entry(self):
        self.assertTrue(CtripCrawler.supports_route("XMN","SIN"))
        self.assertTrue(CtripCrawler.supports_route("SIN","FOC"))
        self.assertFalse(CtripCrawler.supports_route("SZX","SIN"))
        self.assertTrue(CtripCrawler.supports_route("CAN","FOC"))

    def test_adult_tax_total_currency_and_direct_structure(self):
        c=ctrip_candidates(response(),"XMN","SIN","2027-02-07")[0]
        self.assertEqual((c["transfer_count"],c["stopover_count"],c["is_direct"]),(0,0,True))
        self.assertEqual(c["policies"][0]["price"],1900)
        self.assertEqual(c["policies"][0]["currency"],"CNY")
        self.assertEqual(c["arrival_timezone"],"Asia/Singapore")
        self.assertNotIn("opaque-fare-token",json.dumps(c))

    def test_route_date_and_unsuccessful_responses_are_rejected(self):
        for field in ("date","route","status"):
            r=response()
            if field=="date":r["extinfo"][0]["extval"]="2027-02-08"
            if field=="route":r["condition"]["citylst"][1]["city"]="KUL"
            if field=="status":r["ResponseStatus"]["Ack"]="Warning"
            with self.assertRaises(ValueError):ctrip_candidates(r,"XMN","SIN","2027-02-07")

    def test_missing_tax_and_stop_fields_are_unknown_not_zero(self):
        r=response();r["segs"][0]["policys"][0]["prices"][0].pop("tax")
        r["segs"][0]["flgs"][0].pop("isstop")
        c=ctrip_candidates(r,"XMN","SIN","2027-02-07")[0]
        self.assertIsNone(c["policies"][0]["price"])
        self.assertIsNone(c["stopover_count"])
        self.assertIsNone(c["is_direct"])

    def test_unverified_timezone_duration_does_not_invent_complete_segment(self):
        r=response();r["segs"][0]["flgs"][0]["dateinfo"]["jtime"]=90
        c=ctrip_candidates(r,"XMN","SIN","2027-02-07")[0]
        self.assertIsNone(c["departure"])
        self.assertIsNone(c["transfer_count"])

    def test_latest_poll_replaces_disappearing_cheap_policy(self):
        first=response();last=response();last["segs"][0]["policys"][0]["prices"][0]["price"]=1800
        r=parse_captured("ctrip",[{"text":json.dumps(o),"status":200} for o in (first,last)],"XMN","SIN","2027-02-07",[])
        self.assertEqual(r["candidates"][0]["policies"][0]["price"],2200)
        self.assertEqual(len(r["candidates"][0]["policies"]),1)

    def test_empty_success_does_not_manufacture_a_zero_quote(self):
        r=response();r["segs"]=[]
        r=parse_captured("ctrip",[{"text":json.dumps(r),"status":200}],"XMN","SIN","2027-02-07",[])
        self.assertEqual(r["candidates"],[])
        self.assertEqual(r["status"],"unknown_or_failed")

    def test_failed_final_poll_discards_earlier_price(self):
        first=response();last=response();last["ResponseStatus"]["Ack"]="Warning"
        r=parse_captured("ctrip",[{"text":json.dumps(o),"status":200} for o in (first,last)],"XMN","SIN","2027-02-07",[])
        self.assertEqual(r["candidates"],[])
        self.assertEqual(r["status"],"unknown_or_failed")
        self.assertEqual(r["errors"],["response_schema_unverified"])

    def test_tongcheng_bangkok_local_time_is_checked_against_gmt8(self):
        leg={"d":{"sc":"XMN"},"a":{"sc":"BKK"},"dt":"2027-02-07 17:55","at":"2027-02-07 20:15",
             "dtGmt8":"2027-02-07 17:55","atGmt8":"2027-02-07 21:15","f":{"c":"TG611"},"eps":{"t":"FLIGHT"},"st":0,"sts":[]}
        r={"code":200,"data":{"success":True,"trips":{"a":{"segs":[leg],"p":{"cb":"Y","cbs":[{"cb":"Y"}],"bl":3,"p":{"adt":{"tp":1200}}}}}}}
        c=tongcheng_candidates(r)[0]
        self.assertTrue(c["is_direct"])
        self.assertTrue(c["arrival"].endswith("+07:00"))
        r["data"]["trips"]["a"]["segs"][0]["atGmt8"]="2027-02-07 20:15"
        self.assertIsNone(tongcheng_candidates(r)[0]["transfer_count"])


if __name__=="__main__":unittest.main()

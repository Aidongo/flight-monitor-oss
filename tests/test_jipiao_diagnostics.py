"""Structured source projections and unit-scoped coverage tests (synthetic)."""
import copy
import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from unittest.mock import patch

from monitor.jipiao_codec import extract_detail_candidates,valid_live_quote
from monitor.jipiao_provider import JiPiaoProvider
from monitor.model import make_jobs,normalize_config

REQUEST={"provider":"tongcheng","origin":"CAN","destination":"FOC","date":"2040-11-01","adults":1,"cabin":"economy","currency":"CNY"}


def projection(connection=False):
    segments=[{"origin_airport":"CAN","destination_airport":"HFE" if connection else "FOC","flight_no":"MU6551" if connection else "CZ3505",
               "departure":"2040-11-01T06:15","arrival":"2040-11-01T08:30","transport":"flight"}]
    if connection:segments.append({"origin_airport":"HFE","destination_airport":"FOC","flight_no":"MU9085","departure":"2040-11-01T12:35","arrival":"2040-11-01T14:20","transport":"flight"})
    c={"platform":"tongcheng","from_city":"CAN","to_city":"FOC","depart_date":"2040-11-01","departure":segments[0]['departure'],"arrival":segments[-1]['arrival'],
       "flight_no":"/".join(s['flight_no'] for s in segments),"airline":"示例航司","segments":segments,"transfer_count":1 if connection else 0,
       "stopover_count":None if connection else 0,"is_direct":not connection,"itinerary_type":"connecting" if connection else "nonstop",
       "transfer_city_name":"合肥" if connection else None,"policies":[{"cabin":"economy","available":True,"price":691 if connection else 370,
          "price_scope":"itinerary_list_price" if connection else "single_flight_list_price"}]}
    card={"times":['06:15','14:20' if connection else '08:30'],"currency_symbol":"¥","price_minor":67600 if connection else 37000,
          "displayed_prices_minor":[67600,69100] if connection else [37000],"flight_numbers":[] if connection else ['CZ3505'],
          "itinerary_type":c['itinerary_type'],"transfer_label":"中转 合肥" if connection else ''}
    return {"candidates":[c],"rendered_cards":[card]}


class DetailDiagnosticTests(unittest.TestCase):
    def test_normal_filtering_does_not_become_validation_failure(self):
        for change,reason in ((lambda c:c.update(from_city='SZX'),'airport_not_selected'),
                              (lambda c:c['policies'][0].update(cabin='other'),'no_economy_policy'),
                              (lambda c:c['policies'][0].update(available=False),'no_available_economy_policy'),
                              (lambda c:c.update(itinerary_type='stopover',is_direct=False,stopover_count=1),'stopover_not_selected')):
            data=projection();change(data['candidates'][0])
            flights,diag=extract_detail_candidates(data,REQUEST,datetime.now(timezone.utc).isoformat())
            self.assertEqual(flights,[]);self.assertEqual(diag['filtered_counts'],{reason:1});self.assertEqual(diag['unverified_counts'],{})

    def test_missing_data_unrendered_card_and_price_mismatch_have_different_reasons(self):
        for change,reason in ((lambda d:d['candidates'][0].update(departure=None),'date_time_missing'),
                              (lambda d:d.update(rendered_cards=[]),'page_card_not_captured'),
                              (lambda d:d['rendered_cards'][0].update(price_minor=99900,displayed_prices_minor=[]),'price_display_mismatch')):
            data=projection();change(data)
            flights,diag=extract_detail_candidates(data,REQUEST,datetime.now(timezone.utc).isoformat())
            self.assertEqual(flights,[]);self.assertEqual(diag['unverified_counts'],{reason:1})

    def test_unknown_stops_never_assume_direct(self):
        data=projection();data['candidates'][0].update(stopover_count=None,itinerary_type='unknown',is_direct=None)
        flights,diag=extract_detail_candidates(data,REQUEST,datetime.now(timezone.utc).isoformat())
        self.assertEqual(flights,[]);self.assertEqual(diag['unverified_counts'],{'stop_type_unknown':1})

    def test_connection_uses_whole_price_and_retains_unknown_stopovers(self):
        now=datetime.now(timezone.utc);data=projection(True)
        flights,diag=extract_detail_candidates(data,REQUEST,now.isoformat())
        self.assertEqual(diag['accepted_counts'],{'connecting':1});self.assertEqual(flights[0]['price_minor'],69100)
        self.assertEqual(flights[0]['transfer_count'],1);self.assertIsNone(flights[0]['stopover_count'])
        self.assertEqual(flights[0]['visible_promotion_price_minor'],67600);self.assertFalse(flights[0]['promotion_conditions_verified'])
        self.assertTrue(valid_live_quote(flights[0],REQUEST,'verified',now-timedelta(seconds=1),now+timedelta(seconds=1)))
        broken=copy.deepcopy(flights[0]);broken['segments'][1]['origin_airport']='SHA'
        self.assertFalse(valid_live_quote(broken,REQUEST,'verified',now-timedelta(seconds=1),now+timedelta(seconds=1)))

    def test_policy_component_not_a_full_connection_quote(self):
        data=projection(True);data['candidates'][0]['policies'][0]['price_scope']='policy_component_unverified'
        flights,diag=extract_detail_candidates(data,REQUEST,datetime.now(timezone.utc).isoformat())
        self.assertEqual(flights,[]);self.assertEqual(diag['unverified_counts'],{'full_itinerary_price_unverified':1})

    def test_ambiguous_itinerary_not_assigned_a_card_price(self):
        data=projection(True);other=copy.deepcopy(data['candidates'][0]);other['flight_no']='MU6551/MU9086';other['segments'][1]['flight_no']='MU9086'
        data['candidates'].append(other)
        flights,diag=extract_detail_candidates(data,REQUEST,datetime.now(timezone.utc).isoformat())
        self.assertEqual(flights,[]);self.assertEqual(diag['unverified_counts'],{'ambiguous_itinerary':2})

    def test_unverified_connection_or_other_window_does_not_mark_direct_unit_partial(self):
        cfg=normalize_config({'legs':[{'date':REQUEST['date'],'origins':['广州'],'destinations':['福州'],'stops':[0,1],
            'windows':[{'start':'06:00','end':'12:00'},{'start':'12:00','end':'17:00'}]}]})
        jobs=make_jobs(cfg,include_expired=True)
        def result(request,cancelled=None):
            data=projection();data['candidates'][0]['platform']=request['provider']
            quotes,_=extract_detail_candidates(data,request,datetime.now(timezone.utc).isoformat())
            return {'request':request,'status':'partial','provider_status':'quote_received','session_status':'verified','flights':quotes,
                    'errors':['中转价未校验'], 'diagnostics':{'unverified':[
                        {'reason':'full_itinerary_price_unverified','transfer_count':1,'departure_minute':400},
                        {'reason':'price_display_mismatch','transfer_count':0,'departure_minute':800}],
                        'filtered_counts':{'no_available_economy_policy':20}}}
        with tempfile.TemporaryDirectory() as temp:
            provider=JiPiaoProvider(temp)
            with patch.object(provider,'_call',side_effect=result):rows=provider.search_group(jobs)
        morning_direct=next(r for j,r in rows if j['stops']==0 and j['window']['start']==360)
        self.assertEqual(morning_direct['status'],'ok');self.assertEqual(morning_direct['error'],'')
        morning_connect=next(r for j,r in rows if j['stops']==1 and j['window']['start']==360)
        self.assertEqual(morning_connect['status'],'partial');self.assertIn('中转整程价格未校验',morning_connect['error'])


if __name__=='__main__':unittest.main()

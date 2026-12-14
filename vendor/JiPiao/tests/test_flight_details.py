"""Synthetic structure/storage cases; no browser or notification network calls."""
import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from core.flight_details import ctrip_candidates, tongcheng_candidates
from core.models import FlightPrice
from core.storage import PriceStorage, SCHEMA


def ctrip_sample():
    segment={"basinfo":{"flgno":"CZ3505","aircode":"CZ"},"dportinfo":{"aport":"CAN"},"aportinfo":{"aport":"FOC"},
             "dateinfo":{"ddate":"2040-11-01 08:45","adate":"2040-11-01 10:20"},"fsitem":None}
    return {"ResponseStatus":{"Ack":"Success"},"rlt":0,"fltitem":[{"segtpe":1,"mutilstn":[segment],"policyinfo":[
        {"tprice":370,"quantity":9,"classinfor":[{"cgrd":0}],"fnotelst":[{"notetype":4,"notecnt":"经济舱"}]}]}]}


class FlightDetailTests(unittest.TestCase):
    def test_default_route_minimum_never_claims_direct_or_zero_transfers(self):
        value=FlightPrice('ctrip','CAN','FOC','2040-11-01',290).to_dict()
        self.assertIsNone(value['is_direct']);self.assertIsNone(value['transfer_count'])
        self.assertEqual(value['data_grain'],'route_date_minimum')

    def test_nonstop_and_same_flight_stopover_are_distinct(self):
        value=ctrip_candidates(ctrip_sample())[0]
        self.assertEqual((value['transfer_count'],value['stopover_count'],value['is_direct'],value['itinerary_type']),(0,0,True,'nonstop'))
        obj=ctrip_sample();obj['fltitem'][0]['mutilstn'][0]['fsitem']=[{'citycode':'WDS','stopTime':45}]
        value=ctrip_candidates(obj)[0]
        self.assertEqual((value['transfer_count'],value['stopover_count'],value['is_direct'],value['itinerary_type']),(0,1,False,'stopover'))

    def test_missing_stopover_field_stays_unknown(self):
        obj=ctrip_sample();del obj['fltitem'][0]['mutilstn'][0]['fsitem']
        value=ctrip_candidates(obj)[0]
        self.assertEqual(value['transfer_count'],0)
        self.assertIsNone(value['stopover_count']);self.assertIsNone(value['is_direct'])
        self.assertEqual(value['itinerary_type'],'unknown')

    def test_complete_connection_and_airport_change_metadata(self):
        obj=ctrip_sample();first=obj['fltitem'][0]['mutilstn'][0]
        first['aportinfo']['aport']='HFE'
        second=copy.deepcopy(first);second['dportinfo']['aport']='HFE';second['aportinfo']['aport']='FOC'
        second['basinfo']['flgno']='MU9085';second['dateinfo']={'ddate':'2040-11-01 12:35','adate':'2040-11-01 14:20'}
        obj['fltitem'][0]['mutilstn'].append(second)
        value=ctrip_candidates(obj)[0]
        self.assertEqual(value['transfer_count'],1);self.assertEqual(value['itinerary_type'],'connecting')
        self.assertFalse(value['airport_change'])
        second['dportinfo']['aport']='SHA'
        value=ctrip_candidates(obj)[0]
        self.assertEqual(value['transfer_count'],1);self.assertTrue(value['airport_change'])

    def test_invalid_segment_order_does_not_invent_connection_count(self):
        obj=ctrip_sample();obj['fltitem'][0]['mutilstn'][0]['dateinfo']['adate']='2040-11-01 07:00'
        value=ctrip_candidates(obj)[0]
        self.assertIsNone(value['transfer_count']);self.assertIsNone(value['is_direct'])

    def test_duplicate_selling_policies_are_one_itinerary(self):
        obj=ctrip_sample();other=copy.deepcopy(obj['fltitem'][0]);other['policyinfo'][0]['quantity']=None
        obj['fltitem'].append(other);values=ctrip_candidates(obj)
        self.assertEqual(len(values),1);self.assertEqual(len(values[0]['policies']),2)

    def test_tongcheng_nonstop_requires_labeled_filter_evidence(self):
        obj={'success':True,'errorCode':'0','data':{'fs':[{'ft':7,'fis':[{'fc':'5','fd':'仅看直飞'}]}],
             'fl':[{'fn':'CZ3505','dac':'CAN','aac':'FOC','dt':'2040-11-01 08:45','at':'2040-11-01 10:20','lps':[
                 {'ccid':1,'dct':1,'atp':370,'not':'A','pts':[{'tt':2,'td':'经济舱'}],
                  'brs':[{'al':0}],'fs':[{'ft':7,'fcs':['5']}]}]}]}}
        value=tongcheng_candidates(obj)[0];self.assertTrue(value['is_direct'])
        self.assertTrue(value['policies'][0]['available']) # baggage allowance is not inventory
        obj['data']['fs']=[];value=tongcheng_candidates(obj)[0]
        self.assertIsNone(value['stopover_count']);self.assertIsNone(value['is_direct'])

    def test_tongcheng_connecting_segments_keep_missing_stopovers_null(self):
        obj={'success':True,'errorCode':'0','data':{'fps':[{'sc':'合肥','ss':[
             {'fn':'MU6551','dac':'CAN','aac':'HFE','dt':'2040-11-01 06:15','at':'2040-11-01 08:30'},
             {'fn':'MU9085','dac':'HFE','aac':'FOC','dt':'2040-11-01 12:35','at':'2040-11-01 14:20'}],
             'lps':[{'ccid':1,'atp':691,'not':'4','pts':[{'tt':2,'td':'经济舱'}]}]}]}}
        value=tongcheng_candidates(obj)[0]
        self.assertEqual(value['transfer_count'],1);self.assertFalse(value['is_direct'])
        self.assertIsNone(value['stopover_count']);self.assertEqual(value['flight_no'],'MU6551/MU9085')
        self.assertEqual(value['policies'][0]['price_scope'],'itinerary_list_price')

    def test_storage_migration_keeps_old_rows_unknown_and_new_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'old.db'
            with sqlite3.connect(path) as db:
                db.executescript(SCHEMA)
                db.execute("INSERT INTO flight_prices(platform,from_city,to_city,depart_date,price,fetched_at) VALUES('ctrip','CAN','FOC','2040-11-01',290,'2039-01-01 00:00:00')")
            store=PriceStorage(str(path));old=store.last_lowest('CAN','FOC','2040-11-01')
            self.assertEqual(old['price'],290);self.assertIsNone(old['transfer_count']);self.assertEqual(old['itinerary_type'],'unknown')
            fp=FlightPrice('ctrip','CAN','FOC','2040-11-02',330,data_grain='flight_candidate',itinerary_type='connecting',transfer_count=1,is_direct=False,segments=[{'flight_no':'MU6551'}])
            store.save(fp);new=store.last_lowest('CAN','FOC','2040-11-02')
            self.assertEqual(new['transfer_count'],1);self.assertEqual(new['is_direct'],0)
            self.assertEqual(json.loads(new['segments']),fp.segments)


if __name__=='__main__':unittest.main()

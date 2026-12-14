import copy
import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from monitor.google_codec import decode_flights, response_payloads
from monitor.google_provider import GoogleProvider
from monitor.model import canonical, make_jobs, normalize_config
from monitor.notifier import MacNotifier
from monitor.settings import Settings
from monitor.store import Store
from monitor.engine import Engine

NOW = datetime(2026,10,8,tzinfo=timezone.utc)
FIXTURE = (Path(__file__).parent/'fixtures'/'google-flights.txt').read_text()
REJECTED = ")]}'\n\n"+json.dumps([["wrb.fr",None,None,None,None,[13],"generic"]])


class FakeClock:
    def __init__(self): self.now=1000.0
    def __call__(self): return self.now
    def sleep(self, seconds): self.now+=seconds


def config():
    return {"title":"源切换测试", "legs":[{"date":"2027-02-07","origins":["福州"],"destinations":["新加坡"],"windows":[{"start":"06:00","end":"12:00"},{"start":"12:00","end":"17:00"}],"stops":[0,1]}]}


def reply(text=FIXTURE, code='200'):
    return subprocess.CompletedProcess([],0,(text+'\n'+code).encode(),b'')


def frame(payload):
    return json.dumps([["wrb.fr",None,json.dumps(payload)]])


class GoogleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.clock=FakeClock()
        self.provider=GoogleProvider(self.tmp.name, clock=self.clock, sleep=self.clock.sleep, browser=False)
        self.jobs=make_jobs(normalize_config(config()), NOW)
    def tearDown(self): self.tmp.cleanup()

    def test_one_route_fetch_populates_four_independent_comparison_units(self):
        with patch.object(self.provider,'request',return_value=reply()) as request, patch('monitor.google_provider.utcnow',return_value=NOW):
            grouped=self.provider.group_jobs(self.jobs)
            self.assertEqual(len(grouped),1)
            results=self.provider.search_group(grouped[0])
        self.assertEqual(request.call_count,1)
        self.assertEqual(len(results),4)
        morning_direct=next(r for j,r in results if j['stops']==0 and j['window']['start']==360)
        afternoon_direct=next(r for j,r in results if j['stops']==0 and j['window']['start']==720)
        morning_transfer=next(r for j,r in results if j['stops']==1 and j['window']['start']==360)
        self.assertEqual(morning_direct['status'],'partial')
        self.assertEqual(morning_direct['flights'],[])
        self.assertIn('未返回票价',morning_direct['error'])
        self.assertEqual(afternoon_direct['flights'][0]['price_minor'],167400)
        self.assertEqual(afternoon_direct['flights'][0]['source'],'google_flights')
        self.assertTrue(afternoon_direct['flights'][0]['booking_url'].startswith('https://www.google.com/travel/flights?'))
        self.assertEqual(morning_transfer['flights'][0]['flight_number'],'CZ8780/CZ3039')
        self.assertEqual(morning_transfer['flights'][0]['price_minor'],260700)

    def test_grouped_engine_records_all_units_with_only_one_network_call(self):
        store=Store(Path(self.tmp.name)/'test.sqlite');trip=store.save_trip(config())
        notifier=type('Notifier',(),{'send':lambda self,payload:'submitted'})()
        engine=Engine(store,self.provider,notifier)
        run=store.start_run(trip['id'],len(self.jobs))
        try:
            with patch.object(self.provider,'request',return_value=reply()) as request, patch('monitor.google_provider.utcnow',return_value=NOW):
                engine.run(run,self.jobs)
            self.assertEqual(request.call_count,1)
            self.assertEqual(store.get_trip(trip['id'])['latest_run']['job_done'],4)
            self.assertEqual(store.get_trip(trip['id'])['requests_per_cycle'],1)
            self.assertEqual(store.notifications(),[])
        finally: engine.close()

    def test_half_open_window_and_already_departed_quotes(self):
        job=next(j for j in self.jobs if j['stops']==0 and j['window']['start']==720)
        parsed=decode_flights(FIXTURE,['FOC'],['SIN'],'2027-02-07')
        direct=parsed['flights'][0]
        changed=copy.deepcopy(direct);changed['departure']='2027-02-07T17:00'
        self.assertFalse(self.provider._eligible(changed,job,NOW))
        past=datetime(2027,2,7,9,0,tzinfo=timezone.utc)  # 17:00 local
        self.assertFalse(self.provider._eligible(direct,job,past))

    def test_final_streaming_board_and_midnight_are_used(self):
        first=copy.deepcopy(next(response_payloads(FIXTURE)))
        first[3][0][0][1][0][-1]=100
        combined=frame(first)+'\n99\n'+frame([None]*34)+'\n99\n'+FIXTURE.lstrip(")]}'\n")
        result=decode_flights(combined,['FOC'],['SIN'],'2027-02-07')
        self.assertEqual(result['flights'][0]['price_minor'],167400)
        self.assertTrue(any(f['arrival'][11:13]=='00' for f in result['flights']))

    def test_rpc_retries_then_page_fallback_marks_its_source(self):
        payload=next(response_payloads(FIXTURE))
        page="<html>AF_initDataCallback({key: 'ds:1', data:"+json.dumps(payload)+", sideChannel: {}});</html>"
        with patch.object(self.provider,'request',side_effect=[reply(REJECTED),reply(REJECTED),reply(page)]) as request, patch('monitor.google_provider.utcnow',return_value=NOW):
            result=self.provider.search_group(self.jobs)
        self.assertEqual(request.call_count,3)
        self.assertTrue(all(r['coverage']=='google_page_candidates' for j,r in result))
        priced=next(r for j,r in result if r['flights'])
        self.assertEqual(priced['flights'][0]['transport'],'page')

    def test_denied_requests_do_not_fallback_and_cooldown_survives_restart(self):
        with patch.object(self.provider,'request',return_value=reply('Access denied','403')) as request:
            result=self.provider.search_group(self.jobs)
            again=self.provider.search_group(self.jobs)
        self.assertEqual(request.call_count,1)
        self.assertTrue(all(r['status']=='failed' and not r['flights'] for j,r in result+again))
        restarted=GoogleProvider(self.tmp.name,clock=self.clock,sleep=self.clock.sleep)
        with self.assertRaises(ValueError): restarted.ensure_available()
        # A preserved Google cooldown must not block the new JiPiao source.
        state=Settings(self.tmp.name).public()
        self.assertFalse(state['query_deferred'])
        self.assertFalse(state['requires_token'])

    def test_cancelled_group_never_starts_network_request(self):
        with patch.object(self.provider,'request') as request:
            self.assertEqual(self.provider.search_group(self.jobs,cancelled=lambda:True),[])
        request.assert_not_called()

    def test_only_verified_passenger_basis_is_accepted(self):
        with self.assertRaisesRegex(ValueError,'1 位成人'):
            self.provider.validate_config({'adults':2})

    def test_google_notification_names_correct_source(self):
        job=self.jobs[0]
        payload={'events':[{'job':job,'price_minor':90000,'previous_price_minor':100000,'observed_at':'2026-10-08T08:00:00+00:00','quote':{'source':'google_flights','flight_number':'TR175','departure_time':'16:00','arrival_time':'21:00'}}]}
        with patch('monitor.notifier.sys.platform','darwin'), patch('monitor.notifier.subprocess.run',return_value=subprocess.CompletedProcess([],0,'','')) as call:
            self.assertEqual(MacNotifier().send(payload),'submitted')
        script=call.call_args.kwargs['input']
        self.assertIn('Google Flights',script)
        self.assertIn('平台候选价',script)
        self.assertNotIn('携程',script)


class SourceMigrationTests(unittest.TestCase):
    def test_legacy_source_is_preserved_and_new_google_baseline_is_silent(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'db.sqlite'
            old=Store(path);trip=old.save_trip(config())
            legacy=trip['config'];legacy.pop('data_source')
            with old.db() as db:
                db.execute('UPDATE trips SET config=? WHERE id=?',(canonical(legacy),trip['id']))
                db.execute('DELETE FROM trip_revisions')
            oldjob=next(j for j in make_jobs(legacy,NOW) if j['stops']==0 and j['window']['start']==720)
            run=old.start_run(trip['id'],1)
            old.record_observation(run['id'],oldjob,{'status':'ok','flights':[{'source':'legacy','price_minor':200000,'flight_number':'TR175'}]})
            old.finish_run(run['id'])
            switched=Store(path)
            self.assertEqual(switched.use_data_source('google_flights'),1)
            self.assertEqual(switched.use_data_source('google_flights'),0)
            self.assertEqual(switched.get_trip(trip['id'])['revision'],2)
            old_row=next(r for r in switched.detail(trip['id'],1)['prices'] if r['historical'])
            self.assertEqual(old_row['historical']['price_minor'],200000)
            with switched.db() as db:
                for table in ('observations','best','runs'):
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],1)
            newjob=next(j for j in make_jobs(switched.get_trip(trip['id'])['config'],NOW) if j['stops']==0 and j['window']['start']==720)
            run=switched.start_run(trip['id'],1)
            event=switched.record_observation(run['id'],newjob,{'status':'ok','flights':[{'source':'google_flights','price_minor':167400,'flight_number':'TR175'}]})
            switched.finish_run(run['id'])
            self.assertIsNone(event)
            self.assertEqual(switched.notifications(),[])

    def test_switch_preserves_prices_status_and_supersedes_old_pending_notifications(self):
        with tempfile.TemporaryDirectory() as temp:
            store=Store(Path(temp)/'db.sqlite','google_flights');trip=store.save_trip(config())
            legacy={**trip['config'],'data_source':'legacy'}
            with store.db() as db:
                db.execute('UPDATE trips SET config=? WHERE id=?',(canonical(legacy),trip['id']))
                db.execute("UPDATE trip_revisions SET config=?,data_source='legacy' WHERE trip_id=?",(canonical(legacy),trip['id']))
            job=make_jobs(legacy,NOW)[0]
            for price in (100000,90000):
                run=store.start_run(trip['id'],1)
                store.record_observation(run['id'],job,{'status':'ok','flights':[{'price_minor':price,'source':'legacy'}]})
                store.finish_run(run['id'])
            trip=store.save_trip(config(),trip['id']);job=make_jobs(trip['config'],NOW)[0]
            for price in (80000,70000):
                run=store.start_run(trip['id'],1)
                store.record_observation(run['id'],job,{'status':'ok','flights':[{'price_minor':price,'source':'google_flights'}]})
                store.finish_run(run['id'])
            trip=store.change_status(trip['id'],'active')
            self.assertEqual(store.use_data_source('google_flights'),0)
            current=store.get_trip(trip['id'])
            self.assertEqual(current['status'],'active')
            self.assertEqual(current['revision'],2)
            self.assertEqual(current['next_run_at'],trip['next_run_at'])
            self.assertEqual({key:current['summary'][key] for key in ('historical_count','new_low_count')},{'historical_count':1,'new_low_count':1})
            self.assertEqual(len(store.detail(trip['id'])['history']),2)
            self.assertEqual(store.detail(trip['id'])['prices'][0]['historical']['price_minor'],70000)
            self.assertEqual(len(store.pending_notifications()),1)
            self.assertTrue(all(e['quote']['source']=='google_flights' for n in store.pending_notifications() for e in n['payload']['events']))
            self.assertEqual(store.detail(trip['id'],1)['prices'][0]['historical']['price_minor'],90000)
            with store.db() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM trip_revisions WHERE data_source<>'google_flights'").fetchone()[0],1)


if __name__=='__main__': unittest.main()

"""Behavioral tests for primary/backup selection, cancellation and serialization."""
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from monitor.jipiao_provider import JiPiaoProvider
from monitor.model import make_jobs, normalize_config
from monitor.settings import Settings
from monitor.store import Store
from test_jipiao import config, envelope


def failed(request, state="timeout"):
    return {"request":request,"status":"failed","provider_status":state,"session_status":"unknown","flights":[],"errors":[state]}


class FailoverTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.provider=JiPiaoProvider(self.temp.name)
        self.jobs=make_jobs(config(),include_expired=True)

    def tearDown(self):
        self.temp.cleanup()

    def test_primary_covers_all_units_backup_not_called(self):
        def fetch(request,cancelled=None):
            self.assertEqual(request['provider'],'ctrip')
            return envelope(request)
        with patch.object(self.provider,'_call',side_effect=fetch) as call:
            rows=self.provider.search_group(self.jobs)
        self.assertEqual(call.call_count,1)
        self.assertTrue(all(r['provider_routing']['backup_state']=='not_needed' for _,r in rows))
        self.assertTrue(all({q['provider'] for q in r['flights']}=={'ctrip'} for _,r in rows))

    def test_partial_primary_with_valid_quotes_does_not_trigger_backup(self):
        def fetch(request,cancelled=None):
            r=envelope(request);r.update(status='partial',errors=['部分候选未匹配'])
            return r
        with patch.object(self.provider,'_call',side_effect=fetch) as call:
            rows=self.provider.search_group(self.jobs)
        self.assertEqual(call.call_count,1)
        self.assertTrue(all(r['status']=='partial' and not r['provider_routing']['switched'] for _,r in rows))

    def test_backup_only_fills_missing_units_even_if_its_other_prices_are_cheaper(self):
        order=[]
        def fetch(request,cancelled=None):
            order.append(request['provider']);r=envelope(request)
            if request['provider']=='ctrip':r['flights']=r['flights'][:1]
            else:r['flights'][0]['price_minor']=10000
            return r
        with patch.object(self.provider,'_call',side_effect=fetch):rows=self.provider.search_group(self.jobs)
        self.assertEqual(order,['ctrip','tongcheng'])
        morning=next(r for j,r in rows if j['window']['start']==360)
        self.assertEqual(min(q['price_minor'] for q in morning['flights']),37000)
        self.assertEqual(morning['provider_routing']['used_provider'],'ctrip')
        self.assertEqual(len(morning['provider_status']),1)
        self.assertTrue(all(r['provider_routing']['switched'] for j,r in rows if j['window']['start']!=360))

    def test_failure_login_empty_and_daily_minimum_each_trigger_one_backup_attempt(self):
        for state in ('timeout','needs_login','unknown_or_failed','granularity_insufficient'):
            order=[]
            def fetch(request,cancelled=None):
                order.append(request['provider'])
                if request['provider']=='tongcheng':return envelope(request)
                r=failed(request,state)
                if state=='needs_login':r.update(status='needs_login',session_status='needs_login')
                if state=='granularity_insufficient':r.update(status='partial',route_date_minimum_candidates=[{'price_minor':100}])
                return r
            with self.subTest(state=state),patch.object(self.provider,'_call',side_effect=fetch):rows=self.provider.search_group(self.jobs)
            self.assertEqual(order,['ctrip','tongcheng'])
            self.assertTrue(all(r['provider_routing']['switched'] and r['status']=='ok' for _,r in rows))

    def test_next_round_returns_to_primary_after_backup_was_used(self):
        order=[];recovered=False
        def fetch(request,cancelled=None):
            order.append(request['provider'])
            return failed(request) if request['provider']=='ctrip' and not recovered else envelope(request)
        with patch.object(self.provider,'_call',side_effect=fetch):
            first=self.provider.search_group(self.jobs)
            recovered=True
            second=self.provider.search_group(self.jobs)
        self.assertEqual(order,['ctrip','tongcheng','ctrip'])
        self.assertTrue(first[0][1]['provider_routing']['switched'])
        self.assertFalse(second[0][1]['provider_routing']['switched'])

    def test_unverified_international_backup_is_skipped_without_network_call(self):
        cfg=normalize_config({'data_source':'jipiao','legs':[{'date':'2040-02-07','origins':['厦门'],'destinations':['新加坡'],'stops':[0],
            'windows':[{'start':'06:00','end':'12:00'}]}]})
        with patch.object(self.provider,'_call',side_effect=lambda request,cancelled=None:failed(request)) as call:
            result=self.provider.search_group(make_jobs(cfg,include_expired=True))[0][1]
        self.assertEqual(call.call_count,1)
        self.assertEqual(call.call_args.args[0]['provider'],'ctrip')
        self.assertFalse(result['provider_routing']['fallback_queried'])
        self.assertEqual(result['provider_routing']['backup_state'],'unsupported')
        self.assertFalse(result['provider_status'][-1]['query_executed'])
        self.assertEqual(result['flights'],[])

    def test_cancel_between_primary_and_backup_does_not_query_backup(self):
        cancelled=threading.Event()
        def fetch(request,cancelled_callback=None):
            cancelled.set();return failed(request)
        with patch.object(self.provider,'_call',side_effect=fetch) as call:
            self.assertEqual(self.provider.search_group(self.jobs,cancelled.is_set),[])
        self.assertEqual(call.call_count,1)

    def test_cancel_before_child_does_not_start_any_process(self):
        with patch('monitor.jipiao_provider.subprocess.Popen') as spawn:
            self.assertIsNone(self.provider._call({},lambda:True))
        spawn.assert_not_called()

    def test_two_groups_cannot_query_sources_at_the_same_time(self):
        entered,release,second_started=threading.Event(),threading.Event(),threading.Event()
        order=[];active=0;maximum=0;guard=threading.Lock()
        def fetch(request,cancelled=None):
            nonlocal active,maximum
            with guard:
                active+=1;maximum=max(maximum,active);order.append(request['provider']);first=len(order)==1
            try:
                if first:
                    entered.set()
                    self.assertTrue(release.wait(3))
                return failed(request) if request['provider']=='ctrip' else envelope(request)
            finally:
                with guard:active-=1
        def second_group():
            second_started.set();return self.provider.search_group(self.jobs)
        with patch.object(self.provider,'_call',side_effect=fetch),ThreadPoolExecutor(max_workers=2) as pool:
            first=pool.submit(self.provider.search_group,self.jobs)
            try:
                self.assertTrue(entered.wait(2))
                second=pool.submit(second_group)
                self.assertTrue(second_started.wait(2))
            finally:release.set()
            first.result(timeout=4);second.result(timeout=4)
        self.assertEqual(maximum,1)
        self.assertEqual(order,['ctrip','tongcheng','ctrip','tongcheng'])

    def test_waiting_group_can_be_cancelled_without_another_quote(self):
        cancelled=threading.Event()
        self.provider.query_lock.acquire()
        try:
            with patch.object(self.provider,'_call') as call,ThreadPoolExecutor(max_workers=1) as pool:
                future=pool.submit(self.provider.search_group,self.jobs,cancelled.is_set)
                cancelled.set()
                self.assertEqual(future.result(timeout=2),[])
                call.assert_not_called()
        finally:self.provider.query_lock.release()

    def test_failure_keeps_best_and_strategy_metadata_is_saved(self):
        store=Store(Path(self.temp.name)/'test.sqlite')
        trip=store.save_trip(config());job=make_jobs(trip['config'],include_expired=True)[0]
        with patch.object(self.provider,'_call',side_effect=lambda request,cancelled=None:envelope(request)):
            good=self.provider.search(job)
        run=store.start_run(trip['id'],1);store.record_observation(run['id'],job,good);store.finish_run(run['id'])
        with patch.object(self.provider,'_call',side_effect=lambda request,cancelled=None:failed(request)):
            bad=self.provider.search(job)
        run=store.start_run(trip['id'],1);store.record_observation(run['id'],job,bad);store.finish_run(run['id'])
        row=store.detail(trip['id'])['prices'][0]
        self.assertEqual(row['historical']['price_minor'],37000)
        self.assertIsNone(row['current']['price_minor'])
        self.assertEqual(row['current']['provider_routing']['strategy'],'primary_backup')
        self.assertEqual(store.notifications(),[])
        self.assertEqual(store.get_trip(trip['id'])['estimated_requests_per_day'],24)
        self.assertEqual(Settings(self.temp.name).public()['quote_concurrency'],1)


if __name__=='__main__':unittest.main()

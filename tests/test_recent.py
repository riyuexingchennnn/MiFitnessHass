"""Offline regression tests; no credentials or network access required."""
import ast
import asyncio
import datetime as dt
import json
import logging
import pathlib
import time
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1] / 'custom_components/mi_fitness'

class RecentTests(unittest.TestCase):
    def test_snapshot(self):
        tree = ast.parse((ROOT/'coordinator.py').read_text())
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'MiFitnessCoordinator')
        # Exercise production aggregation methods without importing HA.
        cls.bases = []
        cls.body = [n for n in cls.body if getattr(n, 'name', '') in ('_async_update_data','_merge_items','_process_sleep','_build_sleep_history_list')]
        funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
        now = int(dt.datetime(2026,1,2,12,tzinfo=dt.timezone.utc).timestamp())
        day = dt.datetime(2026,1,2,tzinfo=dt.timezone.utc)
        ns = dict(datetime=dt.datetime,timedelta=dt.timedelta,Any=object,json=json,time=types.SimpleNamespace(time=lambda:now),dt_util=types.SimpleNamespace(UTC=dt.timezone.utc,as_local=lambda x:x,now=lambda:dt.datetime.fromtimestamp(now,dt.timezone.utc),start_of_local_day=lambda:day),_LOGGER=logging.getLogger('test'),_SLEEP_STATE_NAMES={2:'deep',3:'light',4:'rem',5:'awake'},MiFitnessAuthError=type('AuthError',(Exception,),{}),MiFitnessApiError=type('ApiError',(Exception,),{}),UpdateFailed=RuntimeError)
        exec((ROOT/'const.py').read_text(),ns)
        exec(compile(ast.Module(body=funcs+[cls],type_ignores=[]),'<coordinator>','exec'),ns)
        c=ns['MiFitnessCoordinator'](); c._live_since=now-36000; c._request_lock=asyncio.Lock(); c._history_status={}
        def row(key,t,value,update=0): return dict(key=key,time=t,value=value,update_time=update)
        bed=now-9*3600; wake=now-4*3600
        records=[row('heart_rate',now-100,{'bpm':70}),row('heart_rate',now-50,{'heart_rate':80}),row('heart_rate',now-40000,{'bpm':99}),row('steps',now-120,{'steps':10},1),row('steps',now-120,{'steps':12},2),row('steps',now-60,{'steps':9}),row('sleep',bed,{'bedtime':bed,'device_wake_up_time':wake-3600,'sleep_duration':240}),row('sleep',bed+1,{'bedtime':bed,'device_wake_up_time':wake,'sleep_duration':540,'sleep_deep_duration':60,'sleep_light_duration':240,'items':[{'state':2,'start_time':bed,'end_time':bed+3600}]}),row('spo2',now-40000,{'spo2':98})]
        async def executor(fn,*args): return records,[]
        async def archive(*args): pass
        c._archive_recent=archive
        c.hass=types.SimpleNamespace(async_add_executor_job=executor); c._fetch_window=lambda *a:None
        d=asyncio.run(c._async_update_data())
        self.assertEqual(d['steps_today'],21); self.assertEqual(d['steps_today_samples'],[[now-120,12],[now-60,9]]); self.assertEqual(d['heart_rate'],80); self.assertEqual(d['heart_rate_avg_today'],83); self.assertEqual(d['sleep_duration'],300); self.assertEqual(d['sleep_wakeup'],wake); self.assertEqual(d['sleep_stages'][0]['label'],'deep'); self.assertNotIn('spo2',d); self.assertEqual(d['heart_rate_samples'],[[now-40000,99],[now-100,70],[now-50,80]]); self.assertEqual(d['spo2_samples'],[[now-40000,98]])
        records[:]=[row('sleep',bed,{'bedtime':bed,'device_wake_up_time':wake,'sleep_duration':540,'items':[{'state':2,'start_time':bed,'end_time':bed+3600},{'state':5,'start_time':bed+3600,'end_time':bed+7200},{'state':3,'start_time':bed+7200,'end_time':wake}]})]
        d=asyncio.run(c._async_update_data()); self.assertEqual(d['sleep_duration'],240); self.assertEqual(d['sleep_efficiency'],80)
        records[:]=[row('heart_rate',now-10,{'bpm':72})]
        d=asyncio.run(c._async_update_data()); self.assertEqual(d['heart_rate'],72); self.assertEqual(d['heart_rate_samples'],[[now-10,72]]); self.assertNotIn('steps_today',d)

if __name__=='__main__': unittest.main()

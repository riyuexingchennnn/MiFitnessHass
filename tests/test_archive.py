import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('history_archive', Path(__file__).resolve().parents[1]/'custom_components/mi_fitness/archive.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class ArchiveTests(unittest.TestCase):
    def test_upsert_and_resume(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'archive.sqlite'
            a=module.HistoryArchive(path)
            row={'key':'heart_rate','time':100,'update_time':100,'value':{'bpm':72}}
            a.save([row],0,200,['heart_rate'],0)
            a.save([{**row,'update_time':99,'value':{'bpm':60}}],0,200)
            self.assertEqual(a.read('heart_rate',0,200)[0]['value'],{'bpm':72})
            a.save([{**row,'update_time':101,'value':{'bpm':75}}],0,200)
            a=module.HistoryArchive(path)
            self.assertEqual(a.read('heart_rate',0,200)[0]['value'],{'bpm':75})
            self.assertEqual(a.pending(('heart_rate','sleep'),0,0),(0,['sleep']))
            a.save([],0,200,['sleep'],0)
            self.assertEqual(a.pending(('heart_rate','sleep'),0,0),(None,[]))
            self.assertEqual(a.summary(0,0),({'heart_rate':1},2))
            self.assertEqual(path.stat().st_mode & 0o777,0o600)

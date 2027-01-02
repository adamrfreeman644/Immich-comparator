"""Synthetic aggregate export tests; no provider credentials or live network."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
def import_file(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    m=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m
BASE=Path(__file__).resolve().parent
comp=import_file('widget_report',BASE.parent/'widget_report.py')

class ComparatorTests(unittest.TestCase):
    def test_only_current_eligible_reviews(self):
        groups=[{'id':'private-a','category':'Visual review','rows':[{'Filename':'private-name'}]},
                {'id':'private-b','category':'Protected'},
                {'id':'private-c','category':'Dates'}]
        report=comp.summarize(groups,['private-a','private-b','stale-review'],True,4)
        self.assertEqual(report['metrics'],{'duplicateGroups':3,'eligibleGroups':2,'protectedGroups':1,
            'currentReviewedGroups':1,'pendingGroups':1,'savedReviewPlans':4,'protectionConfirmed':True,'scanValid':True})
        self.assertNotIn('private',json.dumps(report))
    def test_invalidation(self):
        report=comp.invalidated(3,True)
        self.assertEqual(report['metrics'],{'scanValid':False,'savedReviewPlans':3,'protectionConfirmed':True})
        self.assertNotIn('pendingGroups',report['metrics'])
    def test_generation_and_atomic(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'COMPARATOR_WIDGET_REPORT_DIR':d}):
            old=comp.begin_scan()
            new=comp.invalidate_generation()
            comp.publish(comp.invalidated(1,False),new)
            self.assertFalse(comp.publish(comp.summarize([],[],True,0),old))
            p=Path(d,'immich-comparator.json')
            self.assertFalse(json.loads(p.read_text())['metrics']['scanValid'])
            self.assertEqual(p.stat().st_mode & 0o777,0o640)
            self.assertEqual(len(list(Path(d).iterdir())),1)

if __name__=='__main__':unittest.main(verbosity=2)

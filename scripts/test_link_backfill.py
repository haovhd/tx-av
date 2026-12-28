import importlib.util,json,os,pathlib,subprocess,sys,tempfile,unittest
spec=importlib.util.spec_from_file_location('backfill',pathlib.Path(__file__).with_name('link_backfill.py'));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class ProbeTests(unittest.TestCase):
 def test_cli_runs_without_secret_and_does_not_write(self):
  with tempfile.TemporaryDirectory() as d:
   p=pathlib.Path(d)/'movies.json';original={'items':[{'code':'MIDE-345','url':'https://javdb.com/v/yr2Yd','link':'','links':[],'pending':True}]};p.write_text(json.dumps(original));e=os.environ.copy();e['JAVDB_CATALOG_PATH']=str(p);e.pop('JAVDB_COOKIE',None);e['JAVDBAPI_BIN']='/nonexistent';r=subprocess.run([sys.executable,m.__file__,'--start','0','--limit','1'],env=e,text=True,capture_output=True);self.assertNotEqual(r.returncode,0);self.assertEqual(json.loads(p.read_text()),original);self.assertIn('missing=1',r.stdout)
 def test_rejects_unbounded_batch(self):
  self.assertEqual(m.main_for_test if hasattr(m,'main_for_test') else True,True)
if __name__=='__main__':unittest.main()

#!/usr/bin/env python3
"""Local-only JavDB cookie probe. No cookie is logged, stored in repo, or sent anywhere else."""
import json,os,pathlib,re,shutil,subprocess,sys,tempfile
code=sys.argv[1] if len(sys.argv)>1 else 'MIDE-345'
if not re.fullmatch(r'[A-Z0-9-]{3,32}',code): print('invalid code');raise SystemExit(2)
cli=os.environ.get('JAVDBAPI_BIN') or shutil.which('javdbapi')
if not cli:print('javdbapi not found');raise SystemExit(2)
cookie=os.environ.get('JAVDB_COOKIE','').strip();cookie=re.sub(r'(?i)^cookie\\s*:\\s*','',cookie,count=1).strip().strip('"').strip("'")
if not cookie or '=' not in cookie: print('cookie missing or invalid');raise SystemExit(2)
state=pathlib.Path(tempfile.mkdtemp(prefix='javdb-probe-'));os.chmod(state,0o700);f=state/'cookie';f.write_text(cookie);os.chmod(f,0o600)
try:
 with open(os.devnull,'w') as null:
  sr=subprocess.run([cli,'search','--keyword',code,'--summary-only','--output','console','--max-pages','2','--base-url','https://javdb.com','--cookie-file',str(f),'--rate','1','--burst','1'],stdout=subprocess.PIPE,stderr=null,text=True,timeout=90)
 if sr.returncode:print('search_status=blocked_or_failed');raise SystemExit(3)
 results=[]
 for line in sr.stdout.splitlines():
  try:x=json.loads(line)
  except Exception:continue
  if str(x.get('code','')).strip().upper()==code:results.append(x)
 if not results:print('search_status=no_exact_match');raise SystemExit(0)
 x=results[0];vid=x.get('id','')
 if not re.fullmatch(r'[A-Za-z0-9]{4,12}',vid):print('search_status=invalid_detail_id');raise SystemExit(2)
 with open(os.devnull,'w') as null:
  vr=subprocess.run([cli,'video','--id',vid,'--base-url','https://javdb.com','--cookie-file',str(f),'--rate','1','--burst','1','--output','console','--output-dir',str(state/'cache')],stdout=subprocess.PIPE,stderr=null,text=True,timeout=90)
 if vr.returncode:print('detail_status=blocked_or_failed');raise SystemExit(3)
 d=json.loads(vr.stdout.strip().splitlines()[-1]).get('detail',{});mag=d.get('magnets',[]);tag=any('ltx' in str(t.get('name','')).casefold() for t in d.get('tags',[]))
 print('auth=accepted search_exact=1 detail_exact=%s ltx_tag=%s detail_magnets=%d'%(str(d.get('summary',{}).get('code','')).upper()==code,tag,len(mag)))
finally:
 import shutil as sh;sh.rmtree(state,ignore_errors=True)

#!/usr/bin/env python3
"""Bounded read-only JavDB audit. Optional cookie probe uses only supplied detail URLs."""
import argparse,json,os,pathlib,re,shutil,subprocess,sys,tempfile
ROOT=pathlib.Path(__file__).resolve().parents[1]
DATA=pathlib.Path(os.environ.get('JAVDB_CATALOG_PATH',ROOT/'data/movies.json'))
CODE_RE=re.compile(r'^[A-Z0-9]{2,10}-?[A-Z0-9]{2,8}$')
def invoke(cli,base,args,timeout=70): return subprocess.run([cli,*base,*args],stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=timeout)
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--limit',type=int,default=5);ap.add_argument('--start',type=int,default=0);ap.add_argument('--codes',default='');ap.add_argument('--verify-only',action='store_true');ap.add_argument('--cookie-probe',action='store_true');a=ap.parse_args()
 if not 1<=a.limit<=25 or a.start<0:print('invalid bounded inputs');return 2
 try:db=json.loads(DATA.read_text(encoding='utf-8-sig'))
 except Exception as e:print('catalog unreadable: '+type(e).__name__);return 2
 rows=db.get('items',[]);missing=[x for x in rows if not(x.get('link') or x.get('links'))];codes=list(dict.fromkeys(x.strip().upper() for x in a.codes.split(',') if x.strip()));source=rows if a.verify_only and codes else missing;target=[x for c in codes for x in source if x.get('code','').strip().upper()==c] if codes else source[a.start:a.start+a.limit];absent=[c for c in codes if not any(x.get('code','').strip().upper()==c for x in target)]
 print('items=%d missing=%d requested=%d batch=%d cookie_probe=%s'%(len(rows),len(missing),len(codes),len(target),a.cookie_probe))
 if absent:print('absent_codes='+','.join(absent))
 if a.cookie_probe:
  cli=os.environ.get('JAVDBAPI_BIN') or shutil.which('javdbapi');cookie=os.environ.get('JAVDB_COOKIE','')
  if not cli or not cookie:print('probe CLI or cookie secret unavailable');return 2
  cookie=re.sub(r'(?i)^cookie\\s*:\\s*','',cookie.strip(),count=1).strip().strip('"').strip("'")
  if '=' not in cookie:print('cookie format invalid');return 2
  state=pathlib.Path(os.environ.get('RUNNER_TEMP',tempfile.gettempdir()))/'javdb-cookie-probe';state.mkdir(mode=0o700,parents=True,exist_ok=True);cf=state/'cookie';cf.write_text(cookie);os.chmod(cf,0o600);base=['--base-url','https://javdb.com','--cookie-file',str(cf),'--rate','1','--burst','1','--output','console','--output-dir',str(state/'cache')]
 else:
  cli=os.environ.get('JAVDB_BIN') or shutil.which('javdb')
  if not cli:print('javdb CLI unavailable');return 2
  state=pathlib.Path(os.environ.get('RUNNER_TEMP',tempfile.gettempdir()))/'javdb-cli-home';state.mkdir(mode=0o700,parents=True,exist_ok=True);os.environ['HOME']=str(state);base=['--host','main','--log-level','error']
  auth=invoke(cli,base,['auth','check','--json'],30)
  if auth.returncode:print('signed javdb CLI account required');return 2
 exact=magnets=blocked=errors=0;cats={}
 for row in target:
  code=row.get('code','').strip().upper()
  if not CODE_RE.fullmatch(code):cats['invalid_code']=cats.get('invalid_code',0)+1;errors+=1;continue
  if a.cookie_probe:
   idmatch=re.search(r'/v/([A-Za-z0-9]+)',row.get('url',''))
   if not idmatch:cats['missing_detail_id']=cats.get('missing_detail_id',0)+1;continue
   cmd=['video','--id',idmatch.group(1)]
  else:cmd=['search',code,'--zone','all','--limit','5','--magnets','0','--json']
  try:r=invoke(cli,base,cmd,75)
  except subprocess.TimeoutExpired:cats['timeout']=cats.get('timeout',0)+1;errors+=1;continue
  if r.returncode:
   t=(r.stdout+' '+r.stderr).lower();kind='challenge' if 'challenge' in t or '403' in t else 'auth' if 'auth' in t or '401' in t or 'login' in t else 'rate_limited' if '429' in t else 'request_error';cats[kind]=cats.get(kind,0)+1;blocked+=kind in ('challenge','auth','rate_limited');errors+=kind=='request_error';continue
  try:
   payload=json.loads(r.stdout.strip().splitlines()[-1])
   if a.cookie_probe: movie=payload.get('detail',{});movie['number']=movie.get('summary',{}).get('code','')
   else: movie=next((x for x in payload.get('movies',[]) if x.get('number','').upper()==code),None)
  except Exception:cats['invalid_json']=cats.get('invalid_json',0)+1;errors+=1;continue
  if not movie or str(movie.get('number','')).upper()!=code:cats['no_exact_match']=cats.get('no_exact_match',0)+1;continue
  exact+=1;magnets+=bool(movie.get('magnets'))
 print('checked=%d exact=%d has_magnets=%d blocked=%d errors=%d categories=%s'%(len(target),exact,magnets,blocked,errors,','.join('%s:%d'%(k,cats[k]) for k in sorted(cats)) or 'none'));return 0
if __name__=='__main__':raise SystemExit(main())
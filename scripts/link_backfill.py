#!/usr/bin/env python3
"""Bounded read-only JavDB magnet audit; supports an isolated cookie detail probe."""
import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
ROOT=pathlib.Path(__file__).resolve().parents[1]
DATA=pathlib.Path(os.environ.get('JAVDB_CATALOG_PATH',ROOT/'data/movies.json'))
CODE_RE=re.compile(r'^[A-Z0-9]{2,10}-?[A-Z0-9]{2,8}$')
def invoke(cli,base,args,timeout=70):return subprocess.run([cli,*args,*base],stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=timeout)
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--limit',type=int,default=5);ap.add_argument('--start',type=int,default=0);ap.add_argument('--codes',default='');ap.add_argument('--verify-only',action='store_true');ap.add_argument('--cookie-probe',action='store_true');a=ap.parse_args()
 if not 1<=a.limit<=25 or a.start<0:print('invalid bounded inputs');return 2
 try:db=json.loads(DATA.read_text(encoding='utf-8-sig'))
 except Exception as exc:print('catalog unreadable: '+type(exc).__name__);return 2
 rows=db.get('items',[]);missing=[x for x in rows if not(x.get('link') or x.get('links'))];requested=list(dict.fromkeys(c.strip().upper() for c in a.codes.split(',') if c.strip()));source=rows if a.verify_only and requested else missing;target=[x for c in requested for x in source if x.get('code','').strip().upper()==c] if requested else source[a.start:a.start+a.limit];present={x.get('code','').strip().upper() for x in target};absent=[c for c in requested if c not in present]
 print('items=%d missing=%d requested_codes=%d batch=%d absent=%d cookie_probe=%s'%(len(rows),len(missing),len(requested),len(target),len(absent),a.cookie_probe))
 if absent:print('requested_codes_not_found='+','.join(absent))
 if a.cookie_probe:
  cli=os.environ.get('JAVDBAPI_BIN') or shutil.which('javdbapi');cookie=os.environ.get('JAVDB_COOKIE','')
  if not cli:print('javdbapi CLI unavailable');return 2
  if not cookie:print('JAVDB_COOKIE secret unavailable');return 2
  cookie=re.sub(r'(?i)^\s*cookie\s*:\s*','',cookie.strip(),count=1).strip().strip('"').strip("'")
  if not cookie or '=' not in cookie:print('Cookie header format invalid');return 2
  state=pathlib.Path(os.environ.get('RUNNER_TEMP',tempfile.gettempdir()))/'javdb-cookie-probe';state.mkdir(mode=0o700,parents=True,exist_ok=True);cf=state/'cookie';cf.write_text(cookie,encoding='utf-8');os.chmod(cf,0o600)
  base=['--base-url','https://javdb.com','--cookie-file',str(cf),'--rate','1','--burst','1','--output','console','--output-dir',str(state/'cache')]
 else:
  cli=os.environ.get('JAVDB_BIN') or shutil.which('javdb')
  if not cli:print('javdb CLI unavailable');return 2
  state=pathlib.Path(os.environ.get('RUNNER_TEMP',tempfile.gettempdir()))/'javdb-cli-home';state.mkdir(mode=0o700,parents=True,exist_ok=True);os.environ['HOME']=str(state);base=['--host','main','--log-level','error']
  try:auth=invoke(cli,base,['auth','check','--json'],30)
  except subprocess.TimeoutExpired:print('auth check timed out');return 2
  if auth.returncode:
   u=os.environ.get('JAVDB_USERNAME','');pw=os.environ.get('JAVDB_PASSWORD','')
   if not u or not pw:print('JavDB credentials unavailable');return 2
   try:
    with tempfile.TemporaryDirectory(dir=str(state)) as td:
     f=pathlib.Path(td)/'credentials.json';f.write_text(json.dumps({'username':u,'password':pw}));os.chmod(f,0o600);login=invoke(cli,base,['auth','login','--json','--credentials-file',str(f)],60)
   except subprocess.TimeoutExpired:print('login timed out');return 2
   if login.returncode:print('sign-in failed; no changes made');return 2
 exact=magnet=blocked=errors=0;cats={}
 for row in target:
  code=row.get('code','').strip().upper()
  if not CODE_RE.fullmatch(code):cats['invalid_code']=cats.get('invalid_code',0)+1;errors+=1;continue
  if a.cookie_probe:
   m=re.fullmatch(r'https://javdb\.com/v/([A-Za-z0-9]+)(?:[?#].*)?',row.get('url',''))
   if not m:cats['missing_detail_id']=cats.get('missing_detail_id',0)+1;continue
   cmd=['video','--id',m.group(1)]
  else:cmd=['search',code,'--zone','all','--limit','5','--magnets','0','--json']
  try:r=invoke(cli,base,cmd,75)
  except subprocess.TimeoutExpired:cats['timeout']=cats.get('timeout',0)+1;errors+=1;continue
  if r.returncode:
   txt=(r.stdout+' '+r.stderr).lower();kind='challenge' if 'challenge' in txt or '403' in txt else 'authentication' if 'auth' in txt or 'login' in txt or '401' in txt else 'rate_limited' if '429' in txt else 'request_error';cats[kind]=cats.get(kind,0)+1;blocked+=kind in ('challenge','authentication','rate_limited');errors+=kind=='request_error';continue
  try:
   payload=json.loads(r.stdout.strip().splitlines()[-1])
   if a.cookie_probe:movie=payload.get('detail',{});movie['number']=movie.get('summary',{}).get('code','')
   else:movie=next((v for v in payload.get('movies',[]) if v.get('number',v.get('code','')).strip().upper()==code),None)
  except Exception:cats['invalid_json']=cats.get('invalid_json',0)+1;errors+=1;continue
  if not movie:cats['no_exact_match']=cats.get('no_exact_match',0)+1;continue
  if str(movie.get('number','')).strip().upper()!=code:cats['code_mismatch']=cats.get('code_mismatch',0)+1;continue
  exact+=1;magnet+=bool(movie.get('magnets'))
 print('checked=%d exact=%d has_magnets=%d blocked=%d errors=%d categories=%s'%(len(target),exact,magnet,blocked,errors,','.join('%s:%d'%(k,cats[k]) for k in sorted(cats)) or 'none'));return 0
if __name__=='__main__':raise SystemExit(main())
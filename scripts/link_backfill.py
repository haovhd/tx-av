#!/usr/bin/env python3
"""Read-only, bounded javdbapi probe for existing records missing magnets."""
import argparse,json,os,pathlib,re,subprocess,sys,tempfile
ROOT=pathlib.Path(__file__).resolve().parents[1];DATA=pathlib.Path(os.environ.get('JAVDB_CATALOG_PATH',ROOT/'data/movies.json'))
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--limit',type=int,default=20);ap.add_argument('--start',type=int,default=0);ap.add_argument('--page-cap',type=int,default=2500);a=ap.parse_args()
 if not 1<=a.limit<=25 or a.start<0 or a.page_cap<1:print('invalid bounded inputs',file=sys.stderr);return 2
 try:d=json.loads(DATA.read_text())
 except Exception as e:print('catalog unreadable:',type(e).__name__);return 2
 rows=d.get('items',[]);missing=[x for x in rows if not(x.get('link') or x.get('links'))];target=missing[a.start:a.start+a.limit]
 print('items=%d missing=%d start=%d batch=%d eligible_with_detail_id=%d'%(len(rows),len(missing),a.start,len(target),sum(bool(x.get('url')) for x in target)))
 go=os.environ.get('JAVDBAPI_BIN') or shutil.which('javdbapi') if False else None
 import shutil;go=os.environ.get('JAVDBAPI_BIN') or shutil.which('javdbapi')
 if not go:print('javdbapi CLI unavailable; install failed or binary absent');return 2
 cookie=os.environ.get('JAVDB_COOKIE','')
 if not cookie:print('JAVDB_COOKIE Secret unavailable');return 2
 with tempfile.TemporaryDirectory() as td:
  cookie=re.sub(r'(?i)^\s*cookie\s*:\s*','',cookie.strip(),count=1)
  cookie=cookie.strip().strip('\"').strip("'")
  cookie=re.sub(r'\s*;\s*','; ',cookie)
  if not cookie or '\n' in cookie or '\r' in cookie or '=' not in cookie:
   print('JAVDB_COOKIE format invalid; store only the Request Headers Cookie value');return 2
  cf=pathlib.Path(td)/'cookie';cf.write_text(cookie);os.chmod(cf,0o600)
  found=public=blocked=err=0; reasons={}; exact_count=ltx_count=magnet_count=0
  for x in target:
   url=x.get('url','');m=re.fullmatch(r'https://javdb\.com/v/([A-Za-z0-9]+)(?:[?#].*)?',url)
   if not m:continue
   cmd=[go,'video','--id',m.group(1),'--base-url','https://javdb.com','--cookie-file',str(cf),'--rate','1','--burst','1','--output','console','--output-dir',str(pathlib.Path(td)/'cache')]
   try:r=subprocess.run(cmd,capture_output=True,text=True,timeout=35)
   except subprocess.TimeoutExpired:err+=1;continue
   if r.returncode:
    text=(r.stderr+' '+r.stdout).lower()
    if any(z in text for z in ['challenge','403']): reason='challenge'
    elif any(z in text for z in ['authentication','login','401']): reason='authentication'
    elif '429' in text or 'rate limit' in text or 'rate_limited' in text: reason='rate_limited'
    elif 'cookie' in text: reason='cookie_rejected'
    elif 'parse' in text: reason='parse_error'
    elif 'not found' in text: reason='not_found'
    else: reason='request_or_cli_error'
    reasons[reason]=reasons.get(reason,0)+1
    if reason in ('challenge','authentication','rate_limited'): blocked+=1
    else: err+=1
    continue
   try:obj=json.loads(r.stdout.strip().splitlines()[-1]);detail=obj.get('detail',{});magnets=detail.get('magnets',[])
   except Exception:err+=1;continue
   exact=detail.get('summary',{}).get('code','').strip().upper()==x.get('code','').strip().upper()
   tags=detail.get('tags',[])
   ltx_tag=any('ltx' in str(t.get('name','')).casefold() or 'c7=390' in str(t.get('path','')).casefold() for t in tags)
   if exact:exact_count+=1
   if exact and ltx_tag:ltx_count+=1
   if exact and ltx_tag and magnets:
    magnet_count+=1;found+=len(magnets)
   else:public+=1
  print('checked=%d exact_code=%d ltx_tag=%d ltx_tag_with_magnets=%d magnet_candidates=%d no_candidate=%d blocked_or_auth=%d errors=%d categories=%s'%(len(target),exact_count,ltx_count,magnet_count,found,public,blocked,err,','.join('%s:%d'%(k,reasons[k]) for k in sorted(reasons)) or 'none'))
  return 0
if __name__=='__main__':raise SystemExit(main())

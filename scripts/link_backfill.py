#!/usr/bin/env python3
"""Read-only, bounded javdbapi probe for existing records missing magnets."""
import argparse,json,os,pathlib,re,subprocess,sys,tempfile
ROOT=pathlib.Path(__file__).resolve().parents[1];DATA=pathlib.Path(os.environ.get('JAVDB_CATALOG_PATH',ROOT/'data/movies.json'))
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--limit',type=int,default=20);ap.add_argument('--start',type=int,default=0);ap.add_argument('--page-cap',type=int,default=2500);ap.add_argument('--codes',default='');ap.add_argument('--verify-only',action='store_true');a=ap.parse_args()
 if not 1<=a.limit<=25 or a.start<0 or a.page_cap<1:print('invalid bounded inputs',file=sys.stderr);return 2
 try:d=json.loads(DATA.read_text())
 except Exception as e:print('catalog unreadable:',type(e).__name__);return 2
 rows=d.get('items',[]);missing=[x for x in rows if not(x.get('link') or x.get('links'))];requested=[c.strip().upper() for c in a.codes.split(',') if c.strip()];source=rows if a.verify_only and requested else missing;target=[x for c in dict.fromkeys(requested) for x in source if x.get('code','').strip().upper()==c] if requested else source[a.start:a.start+a.limit]
 missing_codes=[c for c in dict.fromkeys(requested) if not any(x.get('code','').strip().upper()==c for x in target)]
 if missing_codes: print('requested_codes_not_found_in_catalog='+','.join(missing_codes))
 print('items=%d missing=%d requested_codes=%d start=%d batch=%d eligible_with_detail_id=%d forced_search=%s'%(len(rows),len(missing),len(requested),a.start,len(target),sum(bool(x.get('url')) for x in target),bool(a.verify_only and requested)))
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
   if m and not a.verify_only:
    vid=m.group(1)
   else:
    # Resolve missing detail IDs through JavDB's exact-code search; only accept a summary with an identical normalized code.
    search=[go,'search','--keyword',x.get('code',''),'--summary-only','--output','console','--page','1','--max-pages','2','--base-url','https://javdb.com','--cookie-file',str(cf),'--rate','1','--burst','1']
    try:sr=subprocess.run(search,capture_output=True,text=True,timeout=45)
    except subprocess.TimeoutExpired:err+=1;continue
    if sr.returncode:
     text=(sr.stderr+' '+sr.stdout).lower();reason='challenge' if '403' in text or 'challenge' in text else 'authentication' if any(q in text for q in ['login','401','authentication']) else 'rate_limited' if '429' in text or 'rate' in text else 'search_error';reasons[reason]=reasons.get(reason,0)+1;blocked+=reason in ('challenge','authentication','rate_limited');err+=reason=='search_error';continue
    try:
     match=next((json.loads(line) for line in sr.stdout.splitlines() if line.strip() and json.loads(line).get('code','').strip().upper()==x.get('code','').strip().upper()),None)
    except Exception:match=None
    if not match:public+=1;continue
    vid=match.get('id','')
    if not re.fullmatch(r'[A-Za-z0-9]+',vid):err+=1;continue
   cmd=[go,'video','--id',vid,'--base-url','https://javdb.com','--cookie-file',str(cf),'--rate','1','--burst','1','--output','console','--output-dir',str(pathlib.Path(td)/'cache')]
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
   if exact:exact_count+=1
   if exact and magnets:
    magnet_count+=1;found+=len(magnets)
   else:public+=1
  print('checked=%d exact_code=%d exact_code_with_magnets=%d magnet_candidates=%d no_candidate=%d blocked_or_auth=%d errors=%d categories=%s'%(len(target),exact_count,magnet_count,found,public,blocked,err,','.join('%s:%d'%(k,reasons[k]) for k in sorted(reasons)) or 'none'))
  return 0
if __name__=='__main__':raise SystemExit(main())

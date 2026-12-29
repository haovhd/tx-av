#!/usr/bin/env python3
"""Bounded JavDB LTX link backfill; prioritizes newest missing-link catalogue entries."""
import argparse, json, os, pathlib, random, re, sys, time
ROOT=pathlib.Path(__file__).resolve().parents[1]
DATA=pathlib.Path(os.environ.get('JAVDB_CATALOG_PATH',ROOT/'data/movies.json'))
CODE_RE=re.compile(r'^[A-Z0-9]{2,10}(?:-[A-Z0-9]{1,10}){1,3}$')
MIN_DELAY=8.0;MAX_DELAY=12.0
def has_link(row):
 vals=[]
 for k in ('link','links'):
  v=row.get(k);vals.extend(v if isinstance(v,list) else [v])
 return any(isinstance(v,str) and v.strip() for v in vals)
def added_key(row,index):
 v=row.get('added_at',row.get('added',''))
 try:
  if isinstance(v,(int,float)):return (float(v),index)
  if isinstance(v,str):
   from datetime import datetime
   return (datetime.fromisoformat(v.replace('Z','+00:00')).timestamp()*1000,index)
 except Exception:pass
 return (0,index)
def set_links(row,links):
 links=list(dict.fromkeys(x.strip() for x in links if isinstance(x,str) and x.strip()))
 if not links:return False
 row['link']=links[0];row['links']=links;row['linkType']='ed2k' if links[0].startswith('ed2k://') else ('magnet' if links[0].startswith('magnet:?') else 'http');row['linkPending']=False;row['pending_links']=[];return True
def checkpoint(db,changed,publish,end):
 import subprocess
 if changed:
  DATA.write_text(json.dumps(db,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
 if not publish:return
 def run(*cmd):subprocess.run(cmd,cwd=ROOT,check=True)
 print('checkpoint processed=%d new=%d'%(end,changed),flush=True)
 run(sys.executable,'scripts/check_catalog.py')
 if changed:
  run('git','add','--','data/movies.json')
  run('git','commit','-m','chore: 补链进度 %d 条，新增 %d 条'%(end,changed),'--','data/movies.json')
  run('git','push','origin','HEAD:main')

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--limit',type=int,default=100);ap.add_argument('--start',type=int,default=0);ap.add_argument('--codes',default='');ap.add_argument('--dry-run',action='store_true');ap.add_argument('--publish-batches',action='store_true');a=ap.parse_args()
 if not 1<=a.limit<=100 or a.start<0:print('invalid bounded inputs');return 2
 try:db=json.loads(DATA.read_text(encoding='utf-8-sig'))
 except Exception as e:print('catalog unreadable: '+type(e).__name__);return 2
 rows=db.get('items') if isinstance(db,dict) else None
 if not isinstance(rows,list):print('catalog items invalid');return 2
 codes=list(dict.fromkeys(x.strip().upper() for x in a.codes.split(',') if x.strip()))
 if codes:targets=[x for c in codes for x in rows if isinstance(x,dict) and str(x.get('code','')).strip().upper()==c]
 else:
  missing=[(i,x) for i,x in enumerate(rows) if isinstance(x,dict) and not has_link(x)]
  missing.sort(key=lambda pair:added_key(pair[1],pair[0]),reverse=True)
  targets=[x for _,x in missing[a.start:a.start+a.limit]]
 print('items=%d selected=%d requested=%d batch=%d order=newest_missing_first delay=%.1f-%.1fs dry_run=%s'%(len(rows),len(targets),len(codes),len(targets),MIN_DELAY,MAX_DELAY,a.dry_run))
 if not os.environ.get('JAVDB_COOKIE'):print('JAVDB_COOKIE secret unavailable');return 2
 sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent));from cookie_probe import probe_code
 if a.publish_batches and DATA.resolve()!=(ROOT/'data/movies.json').resolve():return 2
 saved=checked=filled=no_match=errors=0
 for index,row in enumerate(targets):
  code=str(row.get('code','')).strip().upper()
  if not CODE_RE.fullmatch(code):errors+=1;print('skip invalid_code '+code)
  else:
   try:r=probe_code(code)
   except Exception:r={'status':'error','category':'request_failed'}
   if r.get('status')=='no_match':no_match+=1
   elif r.get('status')!='ok':errors+=1;print('probe_error code=%s category=%s'%(code,r.get('category','unknown')))
   else:
    checked+=1
    if not has_link(row) and set_links(row,r.get('links',[])):filled+=1;print('filled code=%s ltx_links=%d'%(code,len(r['links'])))
  if not a.dry_run and (index+1==len(targets) or (a.publish_batches and (index+1)%20==0)):
   checkpoint(db,filled-saved,a.publish_batches,index+1)
   saved=filled
  if index+1<len(targets):
   delay=random.uniform(MIN_DELAY,MAX_DELAY);print('next_request_in=%.1fs'%delay,flush=True);time.sleep(delay)
 print('checked=%d filled=%d no_match=%d errors=%d'%(checked,filled,no_match,errors))
 print('catalogue_updated='+str(bool(saved)).lower())
 if errors:
  if not (checked or no_match):return 1
  print('::warning::%d catalogue entries failed; continuing with partial results'%errors)
 return 0
if __name__=='__main__':raise SystemExit(main())
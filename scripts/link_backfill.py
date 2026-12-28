#!/usr/bin/env python3
"""Bounded read-only JavDB cookie audit. Never writes the catalogue."""
import argparse, json, os, pathlib, re, sys
ROOT=pathlib.Path(__file__).resolve().parents[1]
DATA=pathlib.Path(os.environ.get('JAVDB_CATALOG_PATH',ROOT/'data/movies.json'))
CODE_RE=re.compile(r'^[A-Z0-9]{2,10}-?[A-Z0-9]{2,8}$')
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--limit',type=int,default=5);ap.add_argument('--start',type=int,default=0);ap.add_argument('--codes',default='');ap.add_argument('--verify-only',action='store_true');ap.add_argument('--cookie-probe',action='store_true');a=ap.parse_args()
 if not 1<=a.limit<=25 or a.start<0: print('invalid bounded inputs');return 2
 try: db=json.loads(DATA.read_text(encoding='utf-8-sig'))
 except Exception as e: print('catalog unreadable: '+type(e).__name__);return 2
 rows=db.get('items',[]);missing=[x for x in rows if not(x.get('link') or x.get('links'))];codes=list(dict.fromkeys(x.strip().upper() for x in a.codes.split(',') if x.strip()));source=rows if a.verify_only and codes else missing;target=[x for c in codes for x in source if x.get('code','').strip().upper()==c] if codes else source[a.start:a.start+a.limit];absent=[c for c in codes if not any(x.get('code','').strip().upper()==c for x in target)]
 print('items=%d missing=%d requested=%d batch=%d cookie_probe=%s'%(len(rows),len(missing),len(codes),len(target),a.cookie_probe))
 if absent: print('absent_codes='+','.join(absent))
 if not a.cookie_probe: print('use --cookie-probe for direct JavDB HTTP test');return 0
 if not os.environ.get('JAVDB_COOKIE'): print('JAVDB_COOKIE secret unavailable');return 2
 sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
 from cookie_probe import probe_code
 checked=exact=magnets=blocked=errors=0;cats={}
 for row in target:
  code=str(row.get('code','')).strip().upper()
  if not CODE_RE.fullmatch(code): cats['invalid_code']=cats.get('invalid_code',0)+1;errors+=1;continue
  try: result=probe_code(code)
  except Exception as e: result={'status':'error','category':type(e).__name__}
  if result.get('status')=='ok': checked+=1;exact+=1;magnets+=int(result.get('magnets',0)>0)
  elif result.get('status')=='no_match': checked+=1;cats['no_exact_match']=cats.get('no_exact_match',0)+1
  else:
   category=result.get('category','request_error');cats[category]=cats.get(category,0)+1
   if category in ('challenge','auth','rate_limited'): blocked+=1
   else: errors+=1
 print('checked=%d exact=%d has_magnets=%d blocked=%d errors=%d categories=%s'%(checked,exact,magnets,blocked,errors,','.join('%s:%d'%(k,cats[k]) for k in sorted(cats)) or 'none'));return 0
if __name__=='__main__': raise SystemExit(main())
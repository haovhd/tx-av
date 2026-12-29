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

DAYS=(1,3,7,15)
TRANSIENT={'request_failed','http_408','http_500','http_502','http_503','http_504'}
STOP={'login_required':'需要重新登录','missing_cookie':'登录配置无效','http_401':'登录授权失败','challenge':'站点要求验证','rate_limited':'站点限流'}

def select(rows,limit,start,codes,now):
    from cookie_probe import detail_path
    missing=[(i,r) for i,r in enumerate(rows) if not has_link(r) or not detail_path(r.get('url'))]
    if codes:
        lookup={r['code'].strip().upper():r for _,r in missing}
        return [lookup[c] for c in codes if c in lookup][:limit],0
    due=[(i,r) for i,r in missing if (r.get('_backfill',{}).get('next',0)<=now or (r.get('_backfill',{}).get('result')=='no_match' and not r['_backfill'].get('verified')))]
    due.sort(key=lambda pair:added_key(pair[1],pair[0]),reverse=True)
    pool=due[start:]
    n=min(len(pool),limit)
    history=n//5
    recent=pool[:n-history]
    older=sorted(reversed(pool[n-history:]),key=lambda pair:pair[1].get('_backfill',{}).get('last',0))
    return [r for _,r in recent+older[:history]],len(missing)-len(due)

def record(row,result,now):
    prev=row.get('_backfill',{})
    misses=0 if prev.get('result')=='no_match' and not prev.get('verified') else prev.get('misses',0)
    wait=0
    if result in ('no_match','empty'):
        misses+=1
        wait=DAYS[min(misses,4)-1]*86400
    elif result=='filled':
        misses=0
    row['_backfill']=dict(verified=True,last=now,count=prev.get('count',0)+1,result=result,misses=misses,next=now+wait)

def checkpoint(db,changed,publish,end):
    import subprocess
    tmp=DATA.with_suffix('.backfill.tmp')
    tmp.write_text(json.dumps(db,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    os.replace(tmp,DATA)
    if not publish:return
    def run(*cmd):subprocess.run(cmd,cwd=ROOT,check=True)
    run(sys.executable,'scripts/check_catalog.py')
    run('git','add','--','data/movies.json')
    run('git','commit','-m',f'chore: 补链进度 {end} 条，新增 {changed} 条','--','data/movies.json')
    run('git','push','origin','HEAD:main')

def pause():
    delay=random.uniform(MIN_DELAY,MAX_DELAY)
    print(f'next_request_in={delay:.1f}s',flush=True)
    time.sleep(delay)

def main():
    import collections
    begin=time.monotonic()
    ap=argparse.ArgumentParser()
    ap.add_argument('--limit',type=int,default=200)
    ap.add_argument('--start',type=int,default=0)
    ap.add_argument('--codes',default='')
    ap.add_argument('--dry-run',action='store_true')
    ap.add_argument('--publish-batches',action='store_true')
    a=ap.parse_args()
    if not 1<=a.limit<=200 or a.start<0:ap.error('limit 1-200, start >= 0')
    if a.publish_batches and DATA.resolve()!=(ROOT/'data/movies.json').resolve():return 2
    db=json.loads(DATA.read_text(encoding='utf-8-sig'))
    rows=db['items']
    if not isinstance(rows,list):raise ValueError('catalog items invalid')
    codes=list(dict.fromkeys(x.strip().upper() for x in a.codes.split(',') if x.strip()))
    targets,cooling=select(rows,a.limit,a.start,codes,time.time())
    if targets and not os.environ.get('JAVDB_COOKIE'):
        print('::error::缺少 JAVDB_COOKIE，已停止');return 2
    sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
    from cookie_probe import probe_code
    before=sum(map(has_link,rows))
    stats=collections.Counter()
    saved=processed=urls_saved=streak=0
    batches=[]
    stop=''
    print(f'selected={len(targets)} cooling={cooling} dry_run={a.dry_run}',flush=True)
    try:
        for i,row in enumerate(targets,1):
            code=row['code'].strip().upper()
            r={'status':'error','category':'invalid_code'}
            if CODE_RE.fullmatch(code):
                for attempt in range(3):
                    if i>1 or attempt:pause()
                    if attempt:stats['retry']+=1
                    try:r=probe_code(code,row.get('url'))
                    except OSError:r={'status':'error','category':'request_failed'}
                    if r.get('category') not in TRANSIENT:break
            category=r.get('category','unknown')
            if r.get('status')=='no_match':result='no_match'
            elif r.get('status')=='ok':
                if r['url']!=row.get('url'):
                    row['url']=r['url']
                    stats['urls']+=1
                if has_link(row):result='url_only'
                else:result='filled' if set_links(row,r.get('links',[])) else 'empty'
            else:
                result='error'
                stop=STOP.get(category,'')
            streak=streak+1 if result=='error' else 0
            if streak>=5 and not stop:stop='连续 5 条异常，已暂停，请检查搜索或登录状态'
            stats[result]+=1
            processed=i
            record(row,category if result=='error' else result,int(time.time()))
            print(i,code if CODE_RE.fullmatch(code) else 'invalid',row['_backfill']['result'],flush=True)
            if not a.dry_run and (stop or i==len(targets) or (a.publish_batches and i%20==0)):
                delta=stats['filled']-saved
                checkpoint(db,delta,a.publish_batches,i)
                urls_saved=stats['urls']
                saved=stats['filled']
                batches.append((i,delta))
            if stop:break
    finally:
        elapsed=int(time.monotonic()-begin)
        total=len(rows)
        linked=before+saved
        mode='只读预览' if a.dry_run else '已推送' if a.publish_batches else '本地保存'
        lines=['## 磁力补链统计',stop or mode,'','|项目|数量|','|---|---:|',
               f'|已处理 / 选中|{processed} / {len(targets)}|',f'|冷却跳过|{cooling}|',
               f"|可补齐 / 已保存|{stats['filled']} / {saved}|",f"|补齐率|{stats['filled']/max(processed,1):.1%}|",
               f"|详情地址更新 / 已保存|{stats['urls']} / {urls_saved}|",f"|仅补详情地址|{stats['url_only']}|",
               f"|匹配但无链接|{stats['empty']}|",f"|未匹配|{stats['no_match']}|",f"|异常 / 重试|{stats['error']} / {stats['retry']}|",
               f'|全库有链接 / 总数|{linked} / {total}|',f'|缺链 / 覆盖率|{total-linked} / {linked/max(total,1):.2%}|',
               f'|耗时|{elapsed//60} 分 {elapsed%60} 秒|']
        if sys.exc_info()[0]:lines[1]='任务中断，请检查步骤日志'
        elif stats['error'] and stats['error']==processed and not stop:lines[1]='全部检查失败'
        if batches:
            lines+=['','|处理进度|本批补齐|','|---:|---:|']+[f'|{n}|{d}|' for n,d in batches]
        report='\n'.join(lines)+'\n'
        print(report)
        if os.getenv('GITHUB_STEP_SUMMARY'):
            with open(os.environ['GITHUB_STEP_SUMMARY'],'a',encoding='utf8') as f:f.write(report)
    if stop:print('::error::'+stop);return 1
    if stats['error']:
        print(f"::warning::{stats['error']} 条检查异常")
        if stats['error']==processed:return 1
    return 0
if __name__=='__main__':raise SystemExit(main())

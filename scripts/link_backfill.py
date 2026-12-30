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
SOFT={'search_unconfirmed','detail_mismatch','detail_layout'}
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
    groups=[[],[],[]]
    for _,row in pool:
        group=2 if has_link(row) else 0 if detail_path(row.get('url')) else 1
        groups[group].append(row)
    quotas=[limit-limit//5-limit//10,limit//5,limit//10]
    sizes=[min(q,len(g)) for g,q in zip(groups,quotas)]
    for i,g in enumerate(groups):
        sizes[i]+=min(len(g)-sizes[i],limit-sum(sizes))
    result=[]
    for g,n in zip(groups,sizes):
        recent=n-n//5
        result.extend(g[:recent])
        result.extend(sorted(reversed(g[recent:]),key=lambda r:r.get('_backfill',{}).get('last',0))[:n-recent])
    return result,len(missing)-len(due)

def quota(db,now):
    day=time.strftime('%Y-%m-%d',time.gmtime(now+28800))
    state=db.get('_scan_day',{})
    return day,state.get('rounds',0) if state.get('date')==day else 0

def inventory(rows,now):
    from cookie_probe import detail_path
    missing=sum(not detail_path(r.get('url')) for r in rows)
    due=len(select(rows,len(rows),0,[],now)[0])
    return due,missing,sum(not r.get('cover') for r in rows),sum(not r.get('shot') for r in rows)

def record(row,result,now):
    prev=row.get('_backfill',{})
    misses=0 if prev.get('result')=='no_match' and not prev.get('verified') else prev.get('misses',0)
    wait=0
    if result in ('no_match','empty','unconfirmed'):
        misses=misses+1 if prev.get('result')==result else 1
        days=(7,)*4 if has_link(row) else (3,7,15,30) if result=='no_match' else (1,3,7,15) if result=='unconfirmed' else DAYS
        wait=days[min(misses,4)-1]*86400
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
    run('git','commit','-m',f'chore: 补链进度 {end} 条，新增 {changed} 条' if end else 'chore: 记录今日补链轮次','--','data/movies.json')
    publish_checkpoint()

def pause(direct=False,retry=False):
    delay=random.uniform(*( (15,30) if retry else (8,12) ))
    print(f'next_request_in={delay:.1f}s',flush=True)
    time.sleep(delay)

def publish_checkpoint():
    # Rebuild the checkpoint on top of the newest origin/main. Only the local
    # data/movies.json delta is replayed, so remote code/workflow/catalogue
    # updates made during a scan are preserved.
    import subprocess, tempfile
    def git(*args,check=True):
        return subprocess.run(['git',*args],cwd=ROOT,check=check,text=True,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    def show(ref):
        return json.loads(git('show',ref+':data/movies.json').stdout)
    def merge_catalogue(base,local,remote):
        base_by={str(r.get('code','')).upper():r for r in base.get('items',[]) if r.get('code')}
        local_by={str(r.get('code','')).upper():r for r in local.get('items',[]) if r.get('code')}
        for row in remote.get('items',[]):
            code=str(row.get('code','')).upper(); before=base_by.get(code,{}); after=local_by.get(code)
            if not after:continue
            for key,value in after.items():
                if key!='code' and value!=before.get(key):row[key]=value
        if local.get('_scan_day')!=base.get('_scan_day'):
            remote['_scan_day']=local.get('_scan_day',{})
        return remote
    for attempt in range(5):
        pushed=git('push','origin','HEAD:main',check=False)
        if pushed.returncode==0:return
        changed=git('diff-tree','--no-commit-id','--name-only','-r','HEAD').stdout.splitlines()
        if changed!=['data/movies.json']:
            raise RuntimeError('checkpoint commit contains files other than data/movies.json')
        message=git('log','-1','--format=%B').stdout.rstrip()
        base=show('HEAD^');local=json.loads((ROOT/'data/movies.json').read_text(encoding='utf-8-sig'))
        git('fetch','--depth=2','origin','main')
        remote=show('FETCH_HEAD');merged=merge_catalogue(base,local,remote)
        with tempfile.NamedTemporaryFile('w',encoding='utf-8',delete=False) as tmp:
            json.dump(merged,tmp,ensure_ascii=False,separators=(',',':'));tmp_path=pathlib.Path(tmp.name)
        try:
            # The checkpoint commit is already durable locally; switching to
            # FETCH_HEAD only rebuilds that derived commit on the remote tip.
            git('switch','--detach','FETCH_HEAD')
            (ROOT/'data/movies.json').write_bytes(tmp_path.read_bytes())
            subprocess.run([sys.executable,'scripts/check_catalog.py'],cwd=ROOT,check=True)
            git('add','--','data/movies.json')
            if git('diff','--cached','--quiet',check=False).returncode==0:return
            git('commit','-m',message)
        finally:
            tmp_path.unlink(missing_ok=True)
    raise RuntimeError('could not publish checkpoint after 5 remote updates')

def main():
    import collections
    begin=time.monotonic()
    ap=argparse.ArgumentParser()
    ap.add_argument('--limit',type=int,default=200)
    ap.add_argument('--start',type=int,default=0)
    ap.add_argument('--codes',default='')
    ap.add_argument('--dry-run',action='store_true')
    ap.add_argument('--publish-batches',action='store_true')
    ap.add_argument('--diagnostic',action='store_true')
    a=ap.parse_args()
    if not 1<=a.limit<=200 or a.start<0:ap.error('limit 1-200, start >= 0')
    if a.publish_batches and DATA.resolve()!=(ROOT/'data/movies.json').resolve():return 2
    db=json.loads(DATA.read_text(encoding='utf-8-sig'))
    rows=db['items']
    if not isinstance(rows,list):raise ValueError('catalog items invalid')
    codes=list(dict.fromkeys(x.strip().upper() for x in a.codes.split(',') if x.strip()))
    if a.diagnostic:
        if not codes:print('::error::诊断模式必须填写指定番号');return 2
        a.dry_run=True
    targets,cooling=select(rows,a.limit,a.start,codes,time.time())
    due,missing_urls,covers,shots=inventory(rows,time.time())
    day,used=quota(db,time.time())
    print(f'missing={due} 今日已运行 {used} 轮，预计 {(due+a.limit-1)//a.limit} 轮')
    def notice(message):
        print(message)
        if os.getenv('GITHUB_STEP_SUMMARY'):
            with open(os.environ['GITHUB_STEP_SUMMARY'],'a',encoding='utf8') as f:print(message,file=f)
    if not targets or (used>=40 and not a.dry_run):
        notice('无符合条件的影片' if not targets else '北京时间今日已达 40 轮上限')
        return 0
    if targets and not os.environ.get('JAVDB_COOKIE'):
        print('::error::缺少 JAVDB_COOKIE，已停止');return 2
    sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
    from cookie_probe import probe_code,detail_path,checked_page,normalize_cookie,PageError
    import urllib.error
    try:
        home=checked_page('/',normalize_cookie(os.environ['JAVDB_COOKIE']))
        if not re.search(r'logout|sign_out|登出|退出登录|退出登入|/users/edit',home,re.I):
            raise PageError('login_unconfirmed')
        sample=next((r for r in rows if detail_path(r.get('url')) and CODE_RE.fullmatch(r['code'])),None)
        if sample and any(not detail_path(r.get('url')) for r in targets):
            pause()
            if probe_code(sample['code']).get('status')!='ok':raise PageError('search_unconfirmed')
    except (OSError,ValueError,PageError):
        notice('登录或搜索预检未通过，未修改影片记录。请检查登录、站点响应及搜索结果。')
        return 1
    if not a.dry_run:
        db['_scan_day']={'date':day,'rounds':used+1}
        if a.publish_batches:checkpoint(db,0,True,0)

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
                    pause(bool(detail_path(row.get('url'))),attempt>0)
                    if attempt:stats['retry']+=1
                    try:r=probe_code(code,row.get('url'),a.diagnostic)
                    except OSError:r={'status':'error','category':'request_failed'}
                    if r.get('category') not in TRANSIENT:break
            category=r.get('category','unknown')
            if r.get('status')=='no_match':result='no_match'
            elif r.get('status')=='ok':
                if r['url']!=row.get('url'):
                    row['url']=r['url']
                    stats['urls']+=1
                if has_link(row):result='url_only'
                else:
                    result='filled' if set_links(row,r.get('links',[])) else 'empty'
                    if result=='filled':stats['source_'+r.get('source','unknown')]+=1
            else:
                if category in SOFT:
                    result='unconfirmed'
                else:
                    result='error'
                    stop=STOP.get(category,'')
            streak=streak+1 if result=='error' and category in TRANSIENT else 0
            if streak>=5 and not stop:stop='连续 5 条网络异常，已暂停，请检查站点或网络状态'
            stats[result]+=1
            processed=i
            record(row,result,int(time.time()))
            source=r.get('source','') if result=='filled' else ''
            print(i,code if CODE_RE.fullmatch(code) else 'invalid',row['_backfill']['result'],('来源='+source if source else ''),flush=True)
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
               f"|详情页 LTX 补齐|{stats['source_detail']}|",f"|评论区 LTX 补齐|{stats['source_review']}|",
               f"|未知来源补齐|{stats['source_unknown']}|",f"|详情地址更新 / 已保存|{stats['urls']} / {urls_saved}|",f"|仅补详情地址|{stats['url_only']}|",
               f"|匹配但无链接（正常）|{stats['empty']}|",f"|未匹配|{stats['no_match']}|",
               f"|无法确认匹配（跳过）|{stats['unconfirmed']}|",f"|真正异常 / 重试|{stats['error']} / {stats['retry']}|",
               f'|全库有链接 / 总数|{linked} / {total}|',f'|缺链 / 覆盖率|{total-linked} / {linked/max(total,1):.2%}|',
               f'|耗时|{elapsed//60} 分 {elapsed%60} 秒|']
        remaining,urls,cover,shot=inventory(rows,time.time())
        lines.extend([f'|启动可查 / 预计轮数|{due} / {(due+a.limit-1)//a.limit}|',
                      f'|缺详情 / 封面 / 预览|{urls} / {cover} / {shot}|',
                      f'|剩余可查|{remaining}|',f'|今日轮次（北京）|{used+int(not a.dry_run)} / 40|'])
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
    if (remaining and not a.dry_run and not codes and not a.start and used+1<40
            and os.getenv('GITHUB_OUTPUT') and quota(db,time.time())[0]==day):
        with open(os.environ['GITHUB_OUTPUT'],'a') as f:print('more=true',file=f)
    return 0
if __name__=='__main__':raise SystemExit(main())
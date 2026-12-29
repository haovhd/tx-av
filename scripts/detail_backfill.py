"""Independent, resumable, URL-only catalogue repair."""
import csv,hashlib,io,json,os,random,re,subprocess,sys,time
from pathlib import Path
from urllib.request import urlopen
from urllib.parse import urlsplit
from cookie_probe import detail_path,probe_code
from link_backfill import CODE_RE,added_key

DATA=Path('data/movies.json')
STATE=Path('data/detail-progress.json')

def detail_url(value):
    url=str(value or '').strip()
    try:
        parsed=urlsplit(url)
        safe_port=parsed.port in (None,443)
    except ValueError:
        return ''
    if (len(url)>2048 or parsed.scheme!='https' or not parsed.hostname
            or parsed.username or parsed.password or not safe_port
            or re.search(r'[\x00-\x20<>"\\]',url)):
        return ''
    return url

def snapshot():
    def fetch(name,limit):
        with urlopen('https://raw.githubusercontent.com/liqman/ltx-catalogue/main/'+name,timeout=45) as response:
            buf=response.read(limit+1)
        if len(buf)>limit:raise ValueError('snapshot size')
        return buf
    readme=fetch('README.md',250000).decode()
    raw=fetch('data/ltx_catalogue.csv',20000000)
    if hashlib.sha256(raw).hexdigest()!=re.search(r'SHA-256[^`\n]*`([0-9a-f]{64})`',readme)[1]:raise ValueError('snapshot checksum')
    result={}
    for row in csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))):
        code=row['code'].strip().upper()
        if code in result:raise ValueError('duplicate upstream code')
        result[code]=detail_url(row['url'])
    return result

def candidate(row,index):
    upstream=index.get(row['code'].strip().upper())
    if upstream:return upstream
    legacy=re.fullmatch(r'https?://(?:www\.)?javdb570\.com(/v/[A-Za-z0-9]+)/?(?:[?#].*)?',row.get('url') or '',re.I)
    return 'https://javdb.com'+legacy[1] if legacy else ''

def save(db,state,count):
    def git(*args):subprocess.run(['git',*args],check=True)
    for file,obj in [(DATA,db),(STATE,state)]:
        file.write_text(json.dumps(obj,ensure_ascii=False,separators=(',',':')),encoding='utf8')
    subprocess.run([sys.executable,'scripts/check_catalog.py'],check=True,stdout=subprocess.DEVNULL)
    git('add','--',str(DATA),str(STATE))
    git('commit','-m',f'chore: 历史详情地址检查进度 {count} 条','--',str(DATA),str(STATE))
    publish_checkpoint()

def publish_checkpoint():
    # An operator can change the switch while this batch is running.
    import subprocess
    def git(*args):
        return subprocess.check_output(['git',*args],text=True).strip()
    for attempt in range(3):
        if subprocess.run(['git','push','origin','HEAD:main']).returncode==0:return
        git('fetch','--depth=2','origin','main')
        if git('rev-parse','HEAD')==git('rev-parse','FETCH_HEAD'):return
        if git('diff','--name-only','HEAD^','FETCH_HEAD')!='.github/scan-switches.json':
            raise RuntimeError('main changed outside scan switches; refusing to overwrite')
        git('rebase','--onto','FETCH_HEAD','HEAD^')
    raise RuntimeError('could not publish checkpoint')

def detail_stats(total,before,saved,batch=None):
    text=f'总数 {total}；有上游详情地址 {total-before+saved}；缺上游详情地址 {before-saved}'
    if batch is not None:text+=f'；本批补齐 {batch}'
    return text+f'；本轮已保存 {saved}'

def main():
    limit=int(os.getenv('DETAIL_LIMIT','200'))
    if not 1<=limit<=200:raise ValueError('limit 1-200')
    dry=os.getenv('DETAIL_DRY','true')!='false'
    db=json.loads(DATA.read_bytes()); rows=db['items']
    state=json.loads(STATE.read_bytes()) if STATE.exists() else {}
    now=int(time.time());index=snapshot()
    before=sum(not detail_url(row.get('url')) for row in rows)
    print(detail_stats(len(rows),before,0),flush=True)
    todo=[]
    for i,row in enumerate(rows):
        code=row['code'].strip().upper()
        if detail_url(row.get('url')) or not CODE_RE.fullmatch(code):continue
        hint=candidate(row,index)
        if state.get(code,0)>now:continue
        todo.append((not bool(hint),added_key(row,i),code,hint,row))
    if todo and not os.getenv('JAVDB_COOKIE'):raise ValueError('未配置 JAVDB_COOKIE')
    done=found=miss=errors=streak=saved=0;stop=''
    try:
        for _,_,code,hint,row in sorted(todo,key=lambda entry:entry[1],reverse=True)[:limit]:
            if done:time.sleep(random.uniform(5,8) if hint else random.uniform(8,12))
            if hint and not detail_path(hint):
                res={'status':'ok','url':hint,'source':'upstream'}
            else:
                res=probe_code(code,hint)
            status=res.get('status');cat=res.get('category','unknown')
            if status=='ok' and detail_url(res.get('url')):
                row['url']=res['url'];state.pop(code,None);found+=1;streak=0
            elif status=='no_match':
                miss+=1;streak=0;state[code]=int(time.time())+7*86400
            else:
                errors+=1;streak+=1
                if cat in ('login_required','missing_cookie','http_401','rate_limited','challenge') or streak>=5:
                    stop=cat;break
                state[code]=int(time.time())+3600
            done+=1
            print(done,code,status,flush=True)
            if not dry and done%20==0:save(db,state,done);print(detail_stats(len(rows),before,found,found-saved),flush=True);saved=found
        if not dry and done%20:save(db,state,done);print(detail_stats(len(rows),before,found,found-saved),flush=True);saved=found
    finally:
        report=f'## 历史影片详情地址\n\n可查 {len(todo)} · 已请求 {found+miss+errors} · 匹配 {found} · 已推送 {saved} · 未匹配 {miss} · 异常 {errors}\n\n'+('只读预览' if dry else '写入模式')
        report+='\n\n'+detail_stats(len(rows),before,saved)
        if stop:report+=' · 停止原因：'+stop
        print(report)
        if os.getenv('GITHUB_STEP_SUMMARY'):
            with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:print(report,file=f)
    failed=bool(stop or (errors and not found and not miss))
    if not failed and not dry and len(todo)>done and os.getenv('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'],'a') as f:print('more=true',file=f)
    return int(failed)
if __name__=='__main__':sys.exit(main())

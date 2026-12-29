"""Import checked catalogue metadata and download links, including artwork URLs."""
import csv, datetime as dt, hashlib, io, json, os, re, sys
from pathlib import Path
from check_catalog import check
from urllib.request import urlopen

source='https://github.com/liqman/ltx-catalogue'
path=Path('data/movies.json')
def fetch(name, limit):
    base = 'https://raw.githubusercontent.com/liqman/ltx-catalogue/main/'
    with urlopen(base + name, timeout=45) as response:
        content = response.read(limit + 1)
    if len(content) > limit:
        raise ValueError('Snapshot exceeds size limit')
    return content


if len(sys.argv) == 1:
    readme = fetch('README.md', 250000).decode('utf-8')
    digest = re.search(r'SHA-256[^`\n]*`([0-9a-f]{64})`', readme).group(1)
    raw = fetch('data/ltx_catalogue.csv', 20000000)
else:
    raw = Path(sys.argv[1]).read_bytes()
    digest = sys.argv[2]
if hashlib.sha256(raw).hexdigest() != digest:
    raise ValueError('Snapshot checksum mismatch')
old=json.loads(path.read_bytes());new=dict(old,items=[item.copy() for item in old['items']])
known={i['code'].strip().upper() for i in old['items']};seen=set();missing=0

def link_key(value):
    match = re.fullmatch(r'ed2k://\|file\|[^|]+\|[0-9]+\|([a-f0-9]{32})\|(?:h=[a-z2-7]{32}\|)?/', value, re.I)
    if match:
        return ('ed2k', match[1].lower())
    match = re.fullmatch(r'magnet:\?xt=urn:btih:([a-f0-9]{40}|[a-z2-7]{32})(?:&[^|]*)?', value, re.I)
    if match:
        return ('magnet', match[1].lower())
    return None


def append_links(item, raw_links):
    primary = item.get('link') or ''
    links = list(item.get('links', []))
    blocked = item.get('pending_links') or []
    keys = {link_key(v) for v in [primary, *links, *blocked] if isinstance(v, str)}
    added = 0
    for val in raw_links.split(' | '):
        val = val.strip()
        if len(val) > 8192 or re.search(r'''[\x00-\x1f\x7f<>"'`]''', val):
            continue
        key = link_key(val)
        if key and key not in keys:
            keys.add(key)
            links.append(val)
            added += 1
    if added:
        if primary and primary not in links:
            links.insert(0, primary)
        item['links'] = links
        if not primary:
            item.update(link=links[0], linkType=links[0].split(':')[0].lower(),
                        pending=False, linkPending=False)
    return added


by_code = {item['code'].strip().upper(): item for item in new['items']}
added_links = 0
added_urls = 0

added_images = {'cover': 0, 'shot': 0}


def fill_images(item, row):
    from urllib.parse import quote, urlsplit
    for field, size in [('cover', 'w=360&h=500'), ('shot', 'w=900')]:
        if (item.get(field) or '').strip():
            continue
        url = (row.get(field) or '').strip()
        if len(url) > 2048 or not re.fullmatch(r'https://[a-zA-Z0-9.-]+/[^\s<>"\x00-\x1f\x7f\\]+', url):
            continue
        host = urlsplit(url).hostname
        if host in ('cf.javfree.me', 'javfree.me', 'pics.dmm.co.jp') or re.fullmatch(r'c[0-5]\.jdbstatic\.com', host):
            url = '/api/img?' + size + '&u=' + quote(url, safe='')
        elif not re.fullmatch(r'(?:awsimgsrc\.dmm\.(?:com|co\.jp)|image\.mgstage\.com|dl\.getchu\.com|pic\.duga\.jp|storage\d+\.contents\.fc2\.com|img\d*\.javstore\.net|img\d+\.pixhost\.to)', host):
            continue
        item[field] = url
        added_images[field] += 1


def fill_url(item, row):
    fill_images(item, row)
    if (item.get('url') or '').strip():
        return 0
    from urllib.parse import urlsplit
    url = (row.get('url') or '').strip()
    try:
        parsed = urlsplit(url)
        safe_port = parsed.port in (None, 443)
    except ValueError:
        return 0
    if (len(url) > 2048 or parsed.scheme != 'https' or not parsed.hostname
            or parsed.username or parsed.password or not safe_port
            or re.search(r'[\x00-\x20<>"\\]', url)):
        return 0
    item['url'] = url
    return 1

def text(s):return ' '.join(s.replace('<','＜').replace('>','＞').split())
for row in csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))):
    code=row['code'].strip().upper()
    if not re.fullmatch('[A-Z0-9-]{2,32}',code) or code in seen:raise ValueError('Invalid or duplicate code')
    seen.add(code)
    if code in known:
        added_urls += fill_url(by_code[code], row)
        added_links += append_links(by_code[code], row['links'])
        continue
    title,zh=text(row['title']),text(row['title_zh'])
    if not(title or zh):missing+=1;continue
    score=float(row['score'] or 0);votes=int(row['votes'] or 0)
    if not 0<=score<=5 or votes<0:raise ValueError('Invalid rating')
    added_ms=int(dt.datetime.strptime(row['added_at'],'%Y-%m-%d').replace(tzinfo=dt.timezone.utc).timestamp()*1000) if row['added_at'] else 0
    new['items'].append(dict(code=code,title=title or zh,title_zh=zh or title,actors=[text(x) for x in row['actors'].split('|') if text(x)],date=text(row['date']),maker=text(row['maker']),director=text(row['director']),added_at=added_ms,score=score,rawScore=score,votes=votes,genres=[],series='',url='',shot='',cover='',subtitle='',link='',links=[],linkType='',pending_links=[],pending=True,linkPending=True,waiting=False,missing=False,comments=0,likers=0,lists=0,people=0,size=0,_source=source))
    added_urls += fill_url(new['items'][-1], row)
    added_links += append_links(new['items'][-1], row['links'])
print('## 每日 LTX 目录同步')
print()
print('| 项目 | 数量 |')
print('|---|---:|')
print(f'| 上游快照 | {len(seen)} |')
print(f'| 匹配现有影片 | {len(known&seen)} |')
print(f'| 新增影片 | {len(new["items"])-len(old["items"])} |')
print(f'| 缺少标题而跳过 | {missing} |')
print(f'| 新增上游详情地址 | {added_urls} |')
print(f'| 新增封面地址 | {added_images["cover"]} |')
print(f'| 新增预览图地址 | {added_images["shot"]} |')
print(f'| 新增下载链接 | {added_links} |')
print()
print('### 目录校验')
check(old,new)
if any(added_images.values()) or added_urls or added_links or len(new['items'])>len(old['items']):
    new['updated_at']=dt.datetime.now(dt.timezone.utc).isoformat()
    new['catalogue_source']={'repository':source,'upstream':'https://ltxlib.dpdns.org/','sha256':digest}
    tmp=path.with_suffix('.json.tmp')
    with tmp.open('x',encoding='utf8') as f:json.dump(new,f,ensure_ascii=False,allow_nan=False,separators=(',',':'))
    if tmp.stat().st_size > 24*1024*1024:
        raise ValueError('Catalog exceeds Pages safety limit')
    os.replace(tmp,path)
"""Merge trusted same-schema snapshots. No network access."""
from pathlib import Path
import json,datetime,sys,re

def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def merge(db,src):
    norm=lambda x:x['code'].strip().casefold()
    known={norm(x):x for x in db['items']}
    added=filled=0
    for row in src['items']:
        key=norm(row)
        if not key or not isinstance(row.get('links',[]),list):raise ValueError('Invalid record')
        links=[]
        for link in [*row.get('links',[]),row.get('link')]:
            if not link or link in row.get('pending_links',[]) or link in links:continue
            if not re.match(r'^(?:https?://|magnet:\?|ed2k://)\S+$',link,re.I):continue
            links.append(link)
        if key not in known:
            if not isinstance(row.get('title'),str) or not all(isinstance(row.get(k),list) and all(isinstance(v,str) for v in row[k]) for k in ['actors','genres']):raise ValueError('Expected same-schema movies.json')
            x=dict(row,links=[],link='',pending_links=[],pending=not links,linkPending=not links)
            db['items'].append(x);known[key]=x;added+=1
        else:
            x=known[key]
            if x.get('links') or x.get('link') or not links:continue
            filled+=1
        if links:x.update(links=links,link=links[0],linkType=links[0].split(':')[0],pending=False,linkPending=False,pending_links=[])
    if added or filled:db['updated_at']=datetime.datetime.now(datetime.timezone.utc).isoformat()
    print('added',added,'filled',filled,'total',len(db['items']))
    return added+filled
if __name__=='__main__':
    base,source,out=map(Path,sys.argv[1:]);db=read(base)
    changes=merge(db,read(source))
    if not db['items'] or len({i['code'].strip().casefold() for i in db['items']})!=len(db['items']):
        raise ValueError('Empty catalog or duplicate codes')
    if changes:
        with out.open('x',encoding='utf-8') as f:json.dump(db,f,ensure_ascii=False,separators=(',',':'),allow_nan=False)

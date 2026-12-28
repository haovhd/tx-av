#!/usr/bin/env python3
"""Bounded read-only JavDB cookie probe; count only magnets on LTX torrent rows."""
import os, re, sys, urllib.parse, urllib.request, urllib.error, html as html_lib
from html.parser import HTMLParser
BASE='https://javdb.com'
UA='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36'
def normalize_cookie(value):
 value=re.sub(r'(?i)^cookie\s*:\s*','',value.strip()).strip('"\'')
 if '\r' in value or '\n' in value: raise ValueError()
 if '=' not in value:value='_jdb_session='+value
 parts={}
 for bit in value.split(';'):
  k,sep,v=bit.strip().partition('=')
  if sep and k:parts[k]=v.strip().strip('"\'')
 if not parts.get('_jdb_session'):raise ValueError()
 parts.setdefault('over18','1');parts.setdefault('locale','zh')
 return '; '.join(k+'='+v for k,v in parts.items())
class SameHostRedirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,req,fp,code,msg,headers,newurl):
  p=urllib.parse.urlsplit(newurl)
  if p.scheme!='https' or p.hostname!='javdb.com' or p.port not in (None,443):raise ValueError('unexpected redirect')
  return super().redirect_request(req,fp,code,msg,headers,newurl)
OPENER=urllib.request.build_opener(SameHostRedirect())
def get(path,cookie):
 req=urllib.request.Request(BASE+path,headers={'User-Agent':UA,'Accept-Language':'zh-CN,zh;q=0.9','Cookie':cookie})
 with OPENER.open(req,timeout=30) as r:return r.status,r.read(2_000_000).decode('utf-8','replace')
def plain(s):return html_lib.unescape(re.sub(r'<[^>]+>',' ',s))
class RowParser(HTMLParser):
 """Keep each magnet tied to the smallest plausible torrent-row ancestor."""
 def __init__(self):super().__init__(convert_charrefs=True);self.stack=[];self.rows=[]
 def handle_starttag(self,tag,attrs):
  attrs=dict(attrs);tag=tag.lower();node={'tag':tag,'attrs':attrs,'text':'','magnets':[],'parent':self.stack[-1] if self.stack else None}
  if node['parent'] is not None:node['parent']['children'].append(node)
  node['children']=[]
  self.stack.append(node)
  href=attrs.get('href','')
  if tag=='a' and href.lower().startswith('magnet:?'):
   # Select the nearest containing row-like element; never use a page-wide text window.
   cur=node['parent'];chosen=None
   while cur is not None:
    cls=cur['attrs'].get('class','').lower()
    if cur['tag'] in ('article','li') or re.search(r'(^|\s)(item|torrent|magnet|resource|columns)(\s|$)',cls):
     chosen=cur;break
    cur=cur['parent']
   if chosen is not None:chosen['magnets'].append(href)
 def handle_data(self,data):
  for node in self.stack:node['text']+=' '+data
 def handle_endtag(self,tag):
  tag=tag.lower()
  for i in range(len(self.stack)-1,-1,-1):
   if self.stack[i]['tag']==tag:
    del self.stack[i:];break
 def result(self):
  out=[];seen=set()
  def walk(n):
   links=n['magnets']
   # Only emit links for the smallest matching row; nested row wrappers won't duplicate.
   if links:
    label=html_lib.unescape(n['text'])
    if re.search(r'(?<![A-Z0-9])LTX(?![A-Z0-9])',label,re.I):
     for link in links:
      if link not in seen:seen.add(link);out.append(link)
   for child in n['children']:walk(child)
  # Roots aren't retained separately; row nodes are reachable from active parser tree list below.
  for root in self.roots:walk(root)
  return out
 def reset(self):super().reset();self.stack=[];self.roots=[]
 def handle_starttag(self,tag,attrs):
  attrs=dict(attrs);tag=tag.lower();parent=self.stack[-1] if self.stack else None
  node={'tag':tag,'attrs':attrs,'text':'','magnets':[],'children':[],'parent':parent}
  if parent:parent['children'].append(node)
  else:self.roots.append(node)
  self.stack.append(node)
  href=attrs.get('href','')
  if tag=='a' and href.lower().startswith('magnet:?'):
   cur=parent;chosen=None
   while cur is not None:
    cls=cur['attrs'].get('class','').lower()
    if cur['tag'] in ('article','li') or re.search(r'(^|\s)(item|torrent|magnet|resource|columns)(\s|$)',cls):chosen=cur;break
    cur=cur['parent']
   if chosen is not None:chosen['magnets'].append(href)
def ltx_magnets(detail):
 p=RowParser();p.feed(detail);return p.result()
def probe_code(code):
 code=code.upper()
 if not re.fullmatch(r'[A-Z0-9-]{3,32}',code):return {'status':'error','category':'invalid_code'}
 try:cookie=normalize_cookie(os.environ.get('JAVDB_COOKIE',''))
 except ValueError:return {'status':'error','category':'missing_cookie'}
 try:
  status,home=get('/',cookie);challenge=bool(re.search(r'Just a moment|Attention Required',home,re.I))
  if status!=200 or challenge:return {'status':'error','category':'challenge' if challenge else 'auth'}
  _,search=get('/search?q='+urllib.parse.quote(code),cookie);found=[]
  for m in re.finditer(r'href=["\'](/v/[A-Za-z0-9]+)["\']',search,re.I):
   vid=m.group(1);card=search[max(0,m.start()-1800):min(len(search),m.end()+6000)]
   if re.search(r'(?<![A-Z0-9])'+re.escape(code)+r'(?![A-Z0-9])',plain(card),re.I) and vid not in found:found.append(vid)
  if not found:return {'status':'no_match'}
  for vid in found:
   _,detail=get(vid,cookie);m=re.search(r'<h2[^>]*class=["\'][^"\']*title[^"\']*["\'][^>]*>(.*?)</h2>',detail,re.I|re.S);title=plain(m.group(1)) if m else ''
   if not re.search(r'(?<![A-Z0-9])'+re.escape(code)+r'(?![A-Z0-9])',title,re.I):continue
   links=ltx_magnets(detail);return {'status':'ok','magnets':len(links),'links':links}
  return {'status':'error','category':'detail_mismatch'}
 except urllib.error.HTTPError as e:return {'status':'error','category':'rate_limited' if e.code==429 else 'challenge' if e.code==403 else 'http_'+str(e.code)}
 except Exception:return {'status':'error','category':'request_failed'}
def main():
 code=sys.argv[1] if len(sys.argv)>1 else 'MIDE-345';r=probe_code(code)
 if r['status']=='ok':print('search_exact=1 detail_exact=True ltx_magnets=%d'%r['magnets']);return 0
 if r['status']=='no_match':print('search_status=no_exact_match');return 0
 print('probe_status='+r.get('category','failed'));return 2 if r.get('category') in ('invalid_code','missing_cookie') else 3
if __name__=='__main__':raise SystemExit(main())
#!/usr/bin/env python3
"""Bounded read-only JavDB cookie probe; report only LTX-labelled magnets."""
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
class TorrentParser(HTMLParser):
 def __init__(self):super().__init__(convert_charrefs=True);self.items=[];self.stack=[];self.current=None;self.depth=0
 def handle_starttag(self,tag,attrs):
  a=dict(attrs);cls=a.get('class','');tag=tag.lower()
  if self.current is None and tag in ('div','article','li') and re.search(r'(?:item|torrent|magnet|resource)',cls,re.I):
   self.current={'text':'','links':[]};self.depth=1
  elif self.current is not None:
   self.depth+=1
   if tag=='a' and a.get('href','').lower().startswith('magnet:?'):self.current['links'].append(a['href'])
  self.stack.append(tag)
 def handle_data(self,data):
  if self.current is not None:self.current['text']+=' '+data
 def handle_endtag(self,tag):
  tag=tag.lower()
  if self.current is not None:
   self.depth-=1
   if self.depth<=0:
    if self.current['links']:self.items.append(self.current)
    self.current=None;self.depth=0
  if self.stack:
   try:self.stack=self.stack[:len(self.stack)-1-self.stack[::-1].index(tag)]
   except ValueError:pass
def ltx_magnets(detail):
 # Associate visible torrent title (e.g. "av4ch.com@MIDE-345.mp4 LTX") with its magnet.
 p=TorrentParser();p.feed(detail)
 found=[]
 for item in p.items:
  name=html_lib.unescape(item['text'])
  if re.search(r'(?<![A-Z0-9])LTX(?![A-Z0-9])',name,re.I):found.extend(item['links'])
 # Conservative fallback for layouts where torrent cards are not recognized: pair magnet anchors with nearby rendered text.
 if not found:
  for m in re.finditer(r'href=["\'](magnet:\?[^"\']+)["\']',detail,re.I):
   snippet=detail[max(0,m.start()-2500):min(len(detail),m.end()+1000)]
   if re.search(r'(?<![A-Z0-9])LTX(?![A-Z0-9])',plain(snippet),re.I):found.append(html_lib.unescape(m.group(1)))
 return list(dict.fromkeys(found))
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
   c=re.search(r'(?<![A-Z0-9])'+re.escape(code)+r'(?![A-Z0-9])',title,re.I)
   if not c:continue
   links=ltx_magnets(detail)
   return {'status':'ok','magnets':len(links),'links':links}
  return {'status':'error','category':'detail_mismatch'}
 except urllib.error.HTTPError as e:return {'status':'error','category':'rate_limited' if e.code==429 else 'challenge' if e.code==403 else 'http_'+str(e.code)}
 except Exception:return {'status':'error','category':'request_failed'}
def main():
 code=sys.argv[1] if len(sys.argv)>1 else 'MIDE-345';r=probe_code(code)
 if r['status']=='ok':print('search_exact=1 detail_exact=True ltx_magnets=%d'%r['magnets']);return 0
 if r['status']=='no_match':print('search_status=no_exact_match');return 0
 print('probe_status='+r.get('category','failed'));return 2 if r.get('category') in ('invalid_code','missing_cookie') else 3
if __name__=='__main__':raise SystemExit(main())
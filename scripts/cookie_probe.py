#!/usr/bin/env python3
"""Bounded read-only JavDB cookie probe; select every copyable link whose filename contains LTX."""
import os,re,sys,urllib.parse,urllib.request,urllib.error,html as html_lib
BASE='https://javdb.com';UA='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36'
def normalize_cookie(v):
 v=re.sub(r'(?i)^cookie\s*:\s*','',v.strip()).strip('"\'')
 if '\r' in v or '\n' in v:raise ValueError()
 if '=' not in v:v='_jdb_session='+v
 d={}
 for b in v.split(';'):
  k,s,x=b.strip().partition('=')
  if s and k:d[k]=x.strip().strip('"\'')
 if not d.get('_jdb_session'):raise ValueError()
 d.setdefault('over18','1');d.setdefault('locale','zh');return '; '.join(k+'='+x for k,x in d.items())
class Redirect(urllib.request.HTTPRedirectHandler):
 def redirect_request(self,req,fp,code,msg,headers,newurl):
  p=urllib.parse.urlsplit(newurl)
  if p.scheme!='https' or p.hostname!='javdb.com' or p.port not in (None,443):raise ValueError('redirect refused')
  return super().redirect_request(req,fp,code,msg,headers,newurl)
OPENER=urllib.request.build_opener(Redirect())
def get(path,cookie):
 q=urllib.request.Request(BASE+path,headers={'User-Agent':UA,'Accept-Language':'zh-CN,zh;q=0.9','Cookie':cookie})
 with OPENER.open(q,timeout=30) as r:return r.read(2_000_000).decode('utf-8','replace')
def visible(s):return html_lib.unescape(re.sub(r'<[^>]*>',' ',s))
def ltx_links(detail):
 found=[]
 # JavDB copy button stores ED2K/magnet link in data-clipboard-text.
 for tag in re.findall(r'<button\b[^>]*>',detail,re.I):
  if not re.search(r'\bcopy-to-clipboard\b',tag,re.I):continue
  m=re.search(r'data-clipboard-text=["\']([^"\']+)["\']',tag,re.I)
  if not m:continue
  link=html_lib.unescape(m.group(1));decoded=urllib.parse.unquote(link)
  if decoded.startswith('ed2k://'):
   parts=decoded.split('|');name=parts[2] if len(parts)>2 else decoded
  elif decoded.startswith('magnet:?'):
   params=urllib.parse.parse_qs(urllib.parse.urlsplit(decoded).query)
   name=params.get('dn',[''])[0]
  else:name=decoded
  if re.search(r'LTX',name,re.I):found.append(link)
 return list(dict.fromkeys(found))
def probe_code(code):
 code=code.upper()
 if not re.fullmatch(r'[A-Z0-9-]{3,32}',code):return {'status':'error','category':'invalid_code'}
 try:cook=normalize_cookie(os.environ.get('JAVDB_COOKIE',''))
 except ValueError:return {'status':'error','category':'missing_cookie'}
 try:
  home=get('/',cook)
  if re.search(r'Just a moment|Attention Required',home,re.I):return {'status':'error','category':'challenge'}
  search=get('/search?q='+urllib.parse.quote(code),cook);ids=[]
  for m in re.finditer(r'href=["\'](/v/[A-Za-z0-9]+)["\']',search,re.I):
   if re.search(r'(?<![A-Z0-9])'+re.escape(code)+r'(?![A-Z0-9])',visible(search[max(0,m.start()-1800):m.end()+6000]),re.I) and m.group(1) not in ids:ids.append(m.group(1))
  if not ids:return {'status':'no_match'}
  for vid in ids:
   detail=get(vid,cook);h=re.search(r'<h2[^>]*class=["\'][^"\']*title[^"\']*["\'][^>]*>(.*?)</h2>',detail,re.I|re.S)
   if not h or not re.search(r'(?<![A-Z0-9])'+re.escape(code)+r'(?![A-Z0-9])',visible(h.group(1)),re.I):continue
   links=ltx_links(detail);return {'status':'ok','magnets':len(links),'links':links}
  return {'status':'error','category':'detail_mismatch'}
 except urllib.error.HTTPError as e:return {'status':'error','category':'rate_limited' if e.code==429 else 'challenge' if e.code==403 else 'http_'+str(e.code)}
 except Exception:return {'status':'error','category':'request_failed'}
def main():
 r=probe_code(sys.argv[1] if len(sys.argv)>1 else 'MIDE-345')
 if r['status']=='ok':print('search_exact=1 detail_exact=True ltx_links=%d'%r['magnets']);return 0
 if r['status']=='no_match':print('search_status=no_exact_match');return 0
 print('probe_status='+r.get('category','failed'));return 2 if r.get('category') in ('invalid_code','missing_cookie') else 3
if __name__=='__main__':raise SystemExit(main())
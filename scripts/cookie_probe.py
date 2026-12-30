#!/usr/bin/env python3
"""Bounded read-only JavDB cookie probe; select every copyable link whose filename contains LTX."""
import os,re,sys,urllib.parse,urllib.request,urllib.error,html as html_lib
MAX_PAGE_BYTES=8_000_000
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
def get(path,cookie,diagnostic=False):
 headers={'User-Agent':UA,'Accept-Language':'zh-CN,zh;q=0.9','Cookie':cookie}
 if '/reviews/' in path:
  detail=path.split('/reviews/',1)[0]
  headers.update({'X-Requested-With':'XMLHttpRequest','Referer':BASE+detail,
                  'Accept':'text/html, */*; q=0.01'})
 q=urllib.request.Request(BASE+path,headers=headers)
 with OPENER.open(q,timeout=30) as r:raw=r.read(MAX_PAGE_BYTES+1)
 truncated=len(raw)>MAX_PAGE_BYTES
 raw=raw[:MAX_PAGE_BYTES]
 page=raw.decode('utf-8','replace')
 if diagnostic:
  kind='详情页' if path.startswith('/v/') else '搜索页' if path.startswith('/search') else '页面'
  print('诊断 %s bytes=%d truncated=%s review_items=%d review_resources=%d copy_buttons=%d ltx_markers=%d magnet_text=%d ed2k_text=%d'%(
   kind,len(raw),str(truncated).lower(),len(re.findall(r'\breview-item\b',page,re.I)),
   len(re.findall(r'\breview-resource-link\b',page,re.I)),len(re.findall(r'\bcopy-to-clipboard\b',page,re.I)),
   len(re.findall(r'(?<![A-Z0-9])LTX(?![A-Z0-9])',visible(page),re.I)),
   len(re.findall(r'magnet:\?',html_lib.unescape(page),re.I)),len(re.findall(r'ed2k://',html_lib.unescape(page),re.I))),flush=True)
 return page
def visible(s):return html_lib.unescape(re.sub(r'<[^>]*>',' ',s))
def valid_resource(link):
 link=html_lib.unescape(link).strip()
 decoded=urllib.parse.unquote(link)
 if re.fullmatch(r'ed2k://\|file\|[^|\r\n]+\|[0-9]+\|[A-Fa-f0-9]{32}\|(?:h=[A-Za-z2-7]{32}\|)?/',decoded):return link
 if decoded.startswith('magnet:?'):
  xt=urllib.parse.parse_qs(urllib.parse.urlsplit(decoded).query).get('xt',[])
  if any(re.fullmatch(r'urn:btih:(?:[A-Fa-f0-9]{40}|[A-Za-z2-7]{32})',x) for x in xt):return link
 return ''

def resource_name(link):
 decoded=urllib.parse.unquote(html_lib.unescape(link))
 if decoded.startswith('ed2k://'):
  parts=decoded.split('|');return parts[2] if len(parts)>2 else ''
 if decoded.startswith('magnet:?'):
  return urllib.parse.parse_qs(urllib.parse.urlsplit(decoded).query).get('dn',[''])[0]
 return ''

def review_ltx_links(detail):
 ranked=[]
 for position,review in enumerate(re.findall(r'<dt\b[^>]*class=["\'][^"\']*\breview-item\b[^"\']*["\'][^>]*>(.*?)</dt>',detail,re.I|re.S)):
  content=re.search(r'<div\b[^>]*class=["\'][^"\']*\bcontent\b[^"\']*["\'][^>]*>(.*?)</div>',review,re.I|re.S)
  if not content or not re.search(r'(?<![A-Z0-9])LTX(?![A-Z0-9])',visible(content.group(1)),re.I):continue
  body=html_lib.unescape(content.group(1))
  candidates=re.findall(r'data-clipboard-text=["\']([^"\']+)["\']',content.group(1),re.I)
  candidates+=re.findall(r'href=["\']((?:magnet:\?|ed2k://)[^"\']+)["\']',body,re.I)
  candidates+=re.findall(r'magnet:\?[^\s<>"\']+',body,re.I)
  candidates+=re.findall(r'ed2k://\|file\|[^|\r\n<>"]+\|[0-9]+\|[A-Fa-f0-9]{32}\|(?:h=[A-Za-z2-7]{32}\|)?/',body,re.I)
  links=list(dict.fromkeys(x for x in map(valid_resource,candidates) if x))
  if not links:continue
  stamp=re.search(r'<span\b[^>]*class=["\'][^"\']*\btime\b[^"\']*["\'][^>]*>\s*(\d{4}-\d{2}-\d{2})',review,re.I)
  ranked.append((stamp.group(1) if stamp else '',-position,links[0]))
 return [max(ranked)[2]] if ranked else []

def detail_ltx_links(detail):
 # JavDB detail resources are rows with data-date=YYYYMMDD. Newest wins;
 # same-day ties keep the first visible row.
 area=detail
 marker=re.search(r'id=["\']magnets-content["\']',detail,re.I)
 if marker:area=detail[marker.start():]
 rows=list(re.finditer(r'<div\b(?=[^>]*\bclass=["\'][^"\']*\bitem\b[^"\']*["\'])(?=[^>]*\bdata-date=["\'](\d{8})["\'])[^>]*>',area,re.I))
 ranked=[]
 for position,row in enumerate(rows):
  block=area[row.start():(rows[position+1].start() if position+1<len(rows) else len(area))]
  name_match=re.search(r'<div\b[^>]*class=["\'][^"\']*\bmagnet-name\b[^"\']*["\'][^>]*>(.*?)<div\b[^>]*class=["\'][^"\']*\bbuttons\b',block,re.I|re.S)
  name=visible(name_match.group(1)) if name_match else ''
  candidates=re.findall(r'data-clipboard-text=["\']([^"\']+)["\']',block,re.I)
  candidates+=re.findall(r'href=["\']((?:magnet:\?|ed2k://)[^"\']+)["\']',html_lib.unescape(block),re.I)
  for raw in candidates:
   link=valid_resource(raw)
   if not link:continue
   if re.search(r'(?<![A-Z0-9])LTX(?![A-Z0-9])',name or resource_name(link),re.I):
    ranked.append((row.group(1),-position,link));break
 return [max(ranked)[2]] if ranked else []

def ltx_links(detail):
 details=detail_ltx_links(detail)
 if details:return details
 return review_ltx_links(detail)

def detail_path(url):
    m=re.fullmatch(r'https://(?:www\.)?javdb\.com(/v/[a-zA-Z0-9]+)/?(?:[?#].*)?',str(url or '').strip(),re.I)
    return m[1] if m else None

class PageError(Exception):pass

def checked_page(path,cook,diagnostic=False):
    page=get(path,cook,diagnostic)
    if re.search(r'Just a moment|Attention Required|cf-chl-',page,re.I):raise PageError('challenge')
    if re.search(r'''<input[^>]+type=["']password["']|<title[^>]*>\s*(?:登入|登录|Log in|Sign in)|请先登录|請先登入''',page,re.I):raise PageError('login_required')
    return page

def probe_code(code,url='',diagnostic=False):
    code=code.upper()
    if not re.fullmatch(r'[A-Z0-9-]{3,32}',code):return {'status':'error','category':'invalid_code'}
    try:cook=normalize_cookie(os.environ.get('JAVDB_COOKIE',''))
    except ValueError:return {'status':'error','category':'missing_cookie'}
    exact=re.compile(r'(?<![A-Z0-9-])'+re.escape(code)+r'(?![A-Z0-9-])',re.I)
    def inspect(path):
        page=checked_page(path,cook,diagnostic)
        h=re.search(r'''<h2[^>]*class=["'][^"']*title[^"']*["'][^>]*>(.*?)</h2>''',page,re.I|re.S)
        if not h:raise PageError('detail_layout')
        title=visible(h[1]).strip()
        if not exact.match(title):return None
        links=detail_ltx_links(page)
        source='detail' if links else ''
        review_path=''
        tab=re.search(r'<[^>]*class=["\'][^"\']*\breview-tab\b[^"\']*["\'][^>]*\bdata-url=["\']([^"\']+)["\']',page,re.I)
        if tab:
            review_path=html_lib.unescape(tab.group(1))
        if not review_path:
            review_path=path.rstrip('/')+'/reviews/lastest'
        parts=urllib.parse.urlsplit(review_path)
        allowed_prefix=path.rstrip('/')+'/reviews/'
        if (not links and not parts.scheme and not parts.netloc and parts.path.startswith(allowed_prefix)
                and not re.search(r'[\r\n]',review_path)):
            try:
                review_page=checked_page(review_path,cook,diagnostic)
                links=review_ltx_links(review_page)
                if links:source='review'
            except urllib.error.HTTPError as e:
                if e.code not in (404,410):raise
        links=list(dict.fromkeys(links))
        if diagnostic:print('诊断 LTX有效链接=%d 来源=%s'%(len(links),source or 'none'),flush=True)
        return dict(status='ok',url=BASE+path,links=links,magnets=len(links),source=source)
    try:
        known=detail_path(url)
        if known:
            try:
                hit=inspect(known)
                if hit:return hit
            except urllib.error.HTTPError as e:
                if e.code not in (404,410):raise
        search=checked_page('/search?q='+urllib.parse.quote(code),cook,diagnostic)
        ids=[]
        for m in re.finditer(r'''<a\b[^>]*?\bhref\s*=\s*["'](?:https://javdb\.com)?(/v/[a-z0-9]+)\/?(?:[?#][^"']*)?["'][^>]*>(.*?)</a>''',search,re.I|re.S):
            if exact.search(visible(m[2])) and m[1] not in ids:ids.append(m[1])
        if not ids:
            if not known and re.search(r'沒有找到|没有找到|找不到相關|找不到相关|無搜尋結果|没有搜索结果|No results found',visible(search),re.I):return dict(status='no_match')
            raise PageError('search_unconfirmed')
        for path in ids[:3]:
            if path==known:continue
            hit=inspect(path)
            if hit:return hit
        raise PageError('detail_mismatch')
    except PageError as e:return dict(status='error',category=str(e))
    except urllib.error.HTTPError as e:return {'status':'error','category':'rate_limited' if e.code==429 else 'challenge' if e.code==403 else 'http_'+str(e.code)}
    except Exception:return {'status':'error','category':'request_failed'}
def main():
 r=probe_code(sys.argv[1] if len(sys.argv)>1 else 'MIDE-345')
 if r['status']=='ok':print('search_exact=1 detail_exact=True ltx_links=%d'%r['magnets']);return 0
 if r['status']=='no_match':print('search_status=no_exact_match');return 0
 print('probe_status='+r.get('category','failed'));return 2 if r.get('category') in ('invalid_code','missing_cookie') else 3
if __name__=='__main__':raise SystemExit(main())
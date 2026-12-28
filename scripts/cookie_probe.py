#!/usr/bin/env python3
"""Bounded read-only JavDB cookie probe using Python HTTP only."""
import os, re, sys, urllib.parse, urllib.request, urllib.error

BASE = 'https://javdb.com'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36'

def normalize_cookie(value):
    value = re.sub(r'(?i)^cookie\s*:\s*', '', value.strip()).strip('"\'')
    if '\r' in value or '\n' in value: raise ValueError()
    if '=' not in value: value = '_jdb_session=' + value
    parts = {}
    for bit in value.split(';'):
        k, sep, v = bit.strip().partition('=')
        if sep and k: parts[k] = v.strip().strip('"\'')
    if not parts.get('_jdb_session'): raise ValueError()
    parts.setdefault('over18', '1'); parts.setdefault('locale', 'zh')
    return '; '.join(k + '=' + v for k, v in parts.items())

class SameHostRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p = urllib.parse.urlsplit(newurl)
        if p.scheme != 'https' or p.hostname != 'javdb.com' or p.port not in (None, 443): raise ValueError('unexpected redirect')
        return super().redirect_request(req, fp, code, msg, headers, newurl)

OPENER = urllib.request.build_opener(SameHostRedirect())
def get(path, cookie):
    req = urllib.request.Request(BASE + path, headers={'User-Agent': UA, 'Accept-Language':'zh-CN,zh;q=0.9', 'Cookie':cookie})
    with OPENER.open(req, timeout=30) as r: return r.status, r.read(2_000_000).decode('utf-8','replace')

def main():
    code = (sys.argv[1] if len(sys.argv)>1 else 'MIDE-345').upper()
    if not re.fullmatch(r'[A-Z0-9-]{3,32}', code): print('invalid code'); return 2
    try: cookie = normalize_cookie(os.environ.get('JAVDB_COOKIE',''))
    except ValueError: print('cookie missing or invalid'); return 2
    try:
        status, home = get('/', cookie)
        challenge = bool(re.search(r'Just a moment|Attention Required', home, re.I))
        logged = bool(re.search(r'登出|退出|Log\s*out|Sign\s*out|/users/sign_out', home, re.I))
        print('home_http=%d challenge=%s logout_marker=%s'%(status,challenge,logged))
        if status != 200 or challenge: print('home_auth=blocked_or_failed'); return 3
        _, search = get('/search?q='+urllib.parse.quote(code), cookie)
        exact=[]
        for href, text in re.findall(r'<a\b[^>]*href=["\'](/v/[A-Za-z0-9]+)["\'][^>]*>(.*?)</a>', search, re.I|re.S):
            plain=re.sub(r'<[^>]+>',' ',text); plain=urllib.parse.unquote(plain)
            if re.search(r'(?<![A-Z0-9])'+re.escape(code)+r'(?![A-Z0-9])',plain,re.I): exact.append(href)
        if not exact:
            # Search result markup can place the code outside anchor text; accept only exact code in the page and a JavDB detail link.
            ids=list(dict.fromkeys(re.findall(r'href=["\'](/v/[A-Za-z0-9]+)["\']',search,re.I)))
            if re.search(r'(?<![A-Z0-9])'+re.escape(code)+r'(?![A-Z0-9])',re.sub(r'<[^>]+>',' ',search),re.I) and ids: exact=ids[:1]
        if not exact: print('search_status=no_exact_match'); return 0
        _, detail=get(exact[0],cookie)
        m=re.search(r'<h2[^>]*class=["\'][^"\']*title[^"\']*["\'][^>]*>(.*?)</h2>',detail,re.I|re.S)
        title=re.sub(r'<[^>]+>',' ',m.group(1)) if m else ''
        detail_code=''
        c=re.search(r'\b[A-Z0-9]{2,10}-?[A-Z0-9]{2,8}\b',title,re.I)
        if c: detail_code=c.group(0).upper()
        if detail_code != code: print('detail_status=mismatch'); return 3
        magnets=re.findall(r'href=["\'](magnet:\?[^"\']+)["\']',detail,re.I)
        ltx=bool(re.search(r'\bLTX\b',detail,re.I))
        print('search_exact=1 detail_exact=True ltx_marker=%s detail_magnets=%d'%(ltx,len(magnets)))
        return 0
    except urllib.error.HTTPError as e: print('probe_http=%d status=blocked_or_failed'%e.code); return 3
    except Exception: print('probe_status=request_failed'); return 3
if __name__=='__main__': raise SystemExit(main())
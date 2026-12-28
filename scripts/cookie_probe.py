#!/usr/bin/env python3
"""Bounded JavDB cookie probe; never log credentials or write the catalogue."""
import json, os, pathlib, re, shutil, subprocess, sys, tempfile
import urllib.request, urllib.error

UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
      'AppleWebKit/537.36 Chrome/131.0 Safari/537.36')

def normalize_cookie(value):
    value = value.strip().strip('\"\'')
    value = re.sub(r'(?i)^cookie\s*:\s*', '', value)
    if '\r' in value or '\n' in value:
        raise ValueError('multiline cookie')
    if '=' not in value:
        value = '_jdb_session=' + value
    parts = {}
    for part in value.split(';'):
        key, sep, val = part.strip().partition('=')
        if sep and key:
            parts[key] = val.strip().strip('\"\'')
    if not parts.get('_jdb_session'):
        raise ValueError('missing session')
    parts.setdefault('over18', '1')
    parts.setdefault('locale', 'zh')
    return '; '.join(k + '=' + v for k, v in parts.items())

class SameHostRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        from urllib.parse import urlsplit
        parsed = urlsplit(newurl)
        if parsed.scheme != 'https' or parsed.hostname != 'javdb.com' or parsed.port not in (None, 443):
            raise ValueError('unexpected redirect')
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def check_home(cookie):
    req = urllib.request.Request('https://javdb.com/', headers={
        'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9', 'Cookie': cookie})
    try:
        with urllib.request.build_opener(SameHostRedirect()).open(req, timeout=30) as response:
            status = response.status
            html = response.read(2_000_000).decode('utf-8', 'replace')
    except urllib.error.HTTPError as error:
        print('home_http=%d home_status=blocked_or_failed' % error.code)
        return False
    except Exception:
        print('home_status=request_failed')
        return False
    challenge = bool(re.search(r'Just a moment|Attention Required', html, re.I))
    logout = bool(re.search(r'登出|退出|Log\s*out|Sign\s*out|/users/sign_out', html, re.I))
    login = bool(re.search(r'登录|登入|注册|註冊|Sign\s*in|Sign\s*up|Log\s*in', html, re.I))
    print('home_http=%d challenge=%s logout_marker=%s login_marker=%s' %
          (status, challenge, logout, login))
    print('home_auth=' + ('likely_logged_in' if logout and not challenge else 'unconfirmed'))
    return not challenge and status == 200

def main():
    code = sys.argv[1] if len(sys.argv) > 1 else 'MIDE-345'
    if not re.fullmatch(r'[A-Z0-9-]{3,32}', code):
        print('invalid code'); return 2
    cli = os.environ.get('JAVDBAPI_BIN') or shutil.which('javdbapi')
    if not cli:
        print('javdbapi not found'); return 2
    try:
        cookie = normalize_cookie(os.environ.get('JAVDB_COOKIE', ''))
    except ValueError:
        print('cookie missing or invalid; provide session value or cookie header'); return 2
    if not check_home(cookie):
        return 3
    with tempfile.TemporaryDirectory(prefix='javdb-probe-') as directory:
        state = pathlib.Path(directory)
        f = state / 'cookie'; f.write_text(cookie); os.chmod(f, 0o600)
        common = ['--base-url', 'https://javdb.com', '--cookie-file', str(f),
                  '--rate', '1', '--burst', '1', '--output', 'console']
        try:
            sr = subprocess.run([cli, 'search', '--keyword', code, '--summary-only',
                '--max-pages', '2', *common], stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, timeout=90)
            if sr.returncode:
                print('search_status=blocked_or_failed'); return 3
            results = []
            for line in sr.stdout.splitlines():
                try: x = json.loads(line)
                except Exception: continue
                if isinstance(x, dict) and str(x.get('code', '')).strip().upper() == code:
                    results.append(x)
            if not results:
                print('search_status=no_exact_match'); return 0
            vid = results[0].get('id', '')
            if not isinstance(vid, str) or not re.fullmatch(r'[A-Za-z0-9]{4,12}', vid):
                print('search_status=invalid_detail_id'); return 2
            vr = subprocess.run([cli, 'video', '--id', vid, *common,
                '--output-dir', str(state / 'cache')], stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, timeout=90)
            if vr.returncode:
                print('detail_status=blocked_or_failed'); return 3
            d = json.loads(vr.stdout.strip().splitlines()[-1]).get('detail', {})
            exact = str(d.get('summary', {}).get('code', '')).upper() == code
            if not exact:
                print('detail_exact=False detail_status=mismatch'); return 3
            mag = d.get('magnets', [])
            tag = any('ltx' in str(t.get('name', '')).casefold() for t in d.get('tags', []))
            print('search_exact=1 detail_exact=True ltx_tag=%s detail_magnets=%d' % (tag, len(mag)))
            return 0
        except subprocess.TimeoutExpired:
            print('probe_status=timeout'); return 3
        except Exception:
            print('probe_status=invalid_response'); return 3

if __name__ == '__main__':
    raise SystemExit(main())

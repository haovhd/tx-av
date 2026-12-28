#!/usr/bin/env python3
"""Bounded read-only JavDB magnet audit; never mutates catalog records."""
import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = pathlib.Path(os.environ.get('JAVDB_CATALOG_PATH', ROOT / 'data/movies.json'))
CODE_RE = re.compile(r'^[A-Z0-9]{2,10}-?[A-Z0-9]{2,8}$')


def run_cli(go, common, args, timeout):
    return subprocess.run([go, *args, *common], capture_output=True, text=True, timeout=timeout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=10)
    ap.add_argument('--start', type=int, default=0)
    ap.add_argument('--page-cap', type=int, default=2500)
    ap.add_argument('--codes', default='')
    ap.add_argument('--verify-only', action='store_true')
    a = ap.parse_args()
    if not 1 <= a.limit <= 25 or a.start < 0 or a.page_cap < 1:
        print('invalid bounded inputs', file=sys.stderr)
        return 2
    try:
        db = json.loads(DATA.read_text(encoding='utf-8-sig'))
    except Exception as exc:
        print('catalog unreadable: ' + type(exc).__name__)
        return 2
    rows = db.get('items', [])
    missing = [x for x in rows if not (x.get('link') or x.get('links'))]
    requested = list(dict.fromkeys(c.strip().upper() for c in a.codes.split(',') if c.strip()))
    source = rows if a.verify_only and requested else missing
    target = ([x for c in requested for x in source if x.get('code', '').strip().upper() == c]
              if requested else source[a.start:a.start + a.limit])
    matched = {x.get('code', '').strip().upper() for x in target}
    absent = [c for c in requested if c not in matched]
    print('items=%d missing=%d requested_codes=%d start=%d batch=%d detail_url=%d needs_search=%d absent=%d forced_search=%s' % (
        len(rows), len(missing), len(requested), a.start, len(target),
        sum(bool(x.get('url')) for x in target), sum(not bool(x.get('url')) for x in target), len(absent),
        bool(a.verify_only and requested)))
    if absent:
        print('requested_codes_not_found=' + ','.join(absent))
    go = os.environ.get('JAVDB_BIN') or shutil.which('javdb')
    if not go:
        print('javdb CLI unavailable')
        return 2
    common = ['--host', 'main', '--log-level', 'error']
    if os.environ.get('JAVDB_AUTH_STORE'):
        os.environ['HOME'] = os.environ['JAVDB_AUTH_STORE']
    try:
        auth_check = subprocess.run([go, *common, 'auth', 'check', '--json'], capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        print('JavDB auth check timed out; stopped without changes')
        return 2
    if auth_check.returncode:
        username, password = os.environ.get('JAVDB_USERNAME', ''), os.environ.get('JAVDB_PASSWORD', '')
        if not username or not password:
            print('JavDB username/password Secrets unavailable')
            return 2
        with tempfile.TemporaryDirectory() as auth_dir:
            credentials = pathlib.Path(auth_dir) / 'credentials.json'
            credentials.write_text(json.dumps({'username': username, 'password': password}), encoding='utf-8')
            os.chmod(credentials, 0o600)
            try:
                login = subprocess.run([go, *common, 'auth', 'login', '--ocr', '--json', '--credentials-file', str(credentials)], capture_output=True, text=True, timeout=180)
            except subprocess.TimeoutExpired:
                print('JavDB login timed out; stopped without changes')
                return 2
        try:
            verified = subprocess.run([go, *common, 'auth', 'check', '--json'], capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            print('JavDB post-login verification timed out; stopped without changes')
            return 2
        if login.returncode or verified.returncode:
            print('JavDB sign-in failed or captcha challenge requires manual action; no catalog changes made')
            return 2

    exact = search_hits = summaries_magnet = detail_magnet = blocked = errors = 0
    categories = {}
    for item in target:
        code = item.get('code', '').strip().upper()
        if not CODE_RE.fullmatch(code):
            categories['invalid_code'] = categories.get('invalid_code', 0) + 1
            errors += 1
            continue
        try:
            result = run_cli(go, common, ['search', code, '--zone', 'all', '--limit', '5', '--magnets', '0', '--json'], 70)
        except subprocess.TimeoutExpired:
            categories['search_timeout'] = categories.get('search_timeout', 0) + 1
            errors += 1
            continue
        if result.returncode:
            text = (result.stderr + ' ' + result.stdout).lower()
            kind = ('challenge' if 'challenge' in text or '403' in text else
                    'authentication' if 'authentication' in text or 'login' in text or '401' in text else
                    'captcha' if 'captcha' in text else
                    'rate_limited' if '429' in text or 'rate limit' in text else 'search_error')
            categories[kind] = categories.get(kind, 0) + 1
            if kind in ('challenge', 'authentication', 'captcha', 'rate_limited'):
                blocked += 1
            else:
                errors += 1
            continue
        try:
            payload = json.loads(result.stdout.strip().splitlines()[-1])
            movies = payload.get('movies', [])
            doc = next((m for m in movies if m.get('number', m.get('code', '')).strip().upper() == code), None)
            if doc is None:
                categories['no_exact_movie'] = categories.get('no_exact_movie', 0) + 1
                continue
        except Exception:
            categories['invalid_detail_json'] = categories.get('invalid_detail_json', 0) + 1
            errors += 1
            continue
        exact += 1
        magnets = doc.get('magnets', [])
        detail_magnet += bool(magnets)
    print('checked=%d exact_detail=%d cli_search_with_magnets=%d detail_has_magnets=%d blocked_or_auth=%d errors=%d categories=%s' % (
        len(target), exact, exact, detail_magnet, blocked, errors,
        ','.join('%s:%d' % (k, categories[k]) for k in sorted(categories)) or 'none'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

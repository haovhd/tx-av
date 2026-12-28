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
    go = os.environ.get('JAVDBAPI_BIN') or shutil.which('javdbapi')
    if not go:
        print('javdbapi CLI unavailable')
        return 2
    cookie = os.environ.get('JAVDB_COOKIE', '')
    if not cookie:
        print('JAVDB_COOKIE Secret unavailable')
        return 2
    cookie = re.sub(r'(?i)^\s*cookie\s*:\s*', '', cookie.strip(), count=1).strip().strip('"').strip("'")
    cookie = re.sub(r'\s*;\s*', '; ', cookie)
    if not cookie or '\n' in cookie or '\r' in cookie or '=' not in cookie:
        print('JAVDB_COOKIE format invalid')
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        cookie_file = pathlib.Path(tmp) / 'cookie'
        cookie_file.write_text(cookie, encoding='utf-8')
        os.chmod(cookie_file, 0o600)
        common = ['--base-url', 'https://javdb.com', '--cookie-file', str(cookie_file),
                  '--rate', '1', '--burst', '1', '--output', 'console',
                  '--output-dir', str(pathlib.Path(tmp) / 'cache')]
        exact = search_hits = summaries_magnet = detail_magnet = blocked = errors = 0
        categories = {}
        for item in target:
            code = item.get('code', '').strip().upper()
            url = item.get('url', '')
            detail_id = re.fullmatch(r'https://javdb\.com/v/([A-Za-z0-9]+)(?:[?#].*)?', url)
            vid = detail_id.group(1) if detail_id and not a.verify_only else ''
            if not vid:
                if not CODE_RE.fullmatch(code):
                    categories['invalid_code'] = categories.get('invalid_code', 0) + 1
                    errors += 1
                    continue
                try:
                    sr = run_cli(go, common, ['search', '--keyword', code, '--summary-only',
                        '--page', '1', '--max-pages', '2'], 50)
                except subprocess.TimeoutExpired:
                    categories['search_timeout'] = categories.get('search_timeout', 0) + 1
                    errors += 1
                    continue
                if sr.returncode:
                    text = (sr.stderr + ' ' + sr.stdout).lower()
                    kind = ('challenge' if 'challenge' in text or '403' in text else
                            'authentication' if 'authentication' in text or 'login' in text or '401' in text else
                            'rate_limited' if '429' in text or 'rate limit' in text else 'search_error')
                    categories[kind] = categories.get(kind, 0) + 1
                    if kind in ('challenge', 'authentication', 'rate_limited'):
                        blocked += 1
                    else:
                        errors += 1
                    continue
                found = []
                for line in sr.stdout.splitlines():
                    try:
                        result = json.loads(line)
                    except Exception:
                        continue
                    if result.get('code', '').strip().upper() == code:
                        found.append(result)
                found.sort(key=lambda x: (not bool(x.get('availability', {}).get('has_magnet')), x.get('id', '')))
                if not found:
                    categories['search_no_exact_match'] = categories.get('search_no_exact_match', 0) + 1
                    continue
                search_hits += 1
                summary_magnet = any(x.get('availability', {}).get('has_magnet') for x in found)
                summaries_magnet += int(summary_magnet)
                vid = found[0].get('id', '')
                if not re.fullmatch(r'[A-Za-z0-9]+', vid):
                    categories['invalid_video_id'] = categories.get('invalid_video_id', 0) + 1
                    errors += 1
                    continue
            try:
                vr = run_cli(go, common, ['video', '--id', vid], 50)
            except subprocess.TimeoutExpired:
                categories['detail_timeout'] = categories.get('detail_timeout', 0) + 1
                errors += 1
                continue
            if vr.returncode:
                text = (vr.stderr + ' ' + vr.stdout).lower()
                kind = ('challenge' if 'challenge' in text or '403' in text else
                        'authentication' if 'authentication' in text or 'login' in text or '401' in text else
                        'rate_limited' if '429' in text or 'rate limit' in text else 'detail_error')
                categories[kind] = categories.get(kind, 0) + 1
                if kind in ('challenge', 'authentication', 'rate_limited'):
                    blocked += 1
                else:
                    errors += 1
                continue
            try:
                doc = json.loads(vr.stdout.strip().splitlines()[-1]).get('detail', {})
            except Exception:
                categories['invalid_detail_json'] = categories.get('invalid_detail_json', 0) + 1
                errors += 1
                continue
            if doc.get('summary', {}).get('code', '').strip().upper() != code:
                categories['detail_code_mismatch'] = categories.get('detail_code_mismatch', 0) + 1
                continue
            exact += 1
            detail_magnet += bool(doc.get('magnets'))
        print('checked=%d exact_detail=%d search_exact=%d summary_marks_magnet=%d detail_has_magnets=%d blocked_or_auth=%d errors=%d categories=%s' % (
            len(target), exact, search_hits, summaries_magnet, detail_magnet, blocked, errors,
            ','.join('%s:%d' % (k, categories[k]) for k in sorted(categories)) or 'none'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

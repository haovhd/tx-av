#!/usr/bin/env python3
"""Bounded, read-only magnet audit using the current signed JavDB CLI."""
import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = pathlib.Path(os.environ.get('JAVDB_CATALOG_PATH', ROOT / 'data/movies.json'))
CODE_RE = re.compile(r'^[A-Z0-9]{2,10}-?[A-Z0-9]{2,8}$')


def invoke(cli, base, args, timeout=70):
    return subprocess.run([cli, *base, *args], stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=timeout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=5)
    ap.add_argument('--start', type=int, default=0)
    ap.add_argument('--codes', default='')
    ap.add_argument('--verify-only', action='store_true')
    a = ap.parse_args()
    if not 1 <= a.limit <= 25 or a.start < 0:
        print('invalid bounded inputs')
        return 2
    try:
        catalog = json.loads(DATA.read_text(encoding='utf-8-sig'))
    except Exception as exc:
        print('catalog unreadable: ' + type(exc).__name__)
        return 2
    rows = catalog.get('items', [])
    missing = [row for row in rows if not (row.get('link') or row.get('links'))]
    requested = list(dict.fromkeys(code.strip().upper() for code in a.codes.split(',') if code.strip()))
    source = rows if a.verify_only and requested else missing
    target = ([row for code in requested for row in source
               if row.get('code', '').strip().upper() == code]
              if requested else source[a.start:a.start + a.limit])
    found_codes = {row.get('code', '').strip().upper() for row in target}
    absent = [code for code in requested if code not in found_codes]
    print('items=%d missing=%d requested_codes=%d start=%d batch=%d absent=%d forced_search=%s' %
          (len(rows), len(missing), len(requested), a.start, len(target), len(absent),
           bool(a.verify_only and requested)))
    if absent:
        print('requested_codes_not_found=' + ','.join(absent))
    cli = os.environ.get('JAVDB_BIN') or shutil.which('javdb')
    if not cli:
        print('javdb CLI unavailable')
        return 2
    # Keep the CLI's local device/account state inside this ephemeral runner.
    state = pathlib.Path(os.environ.get('RUNNER_TEMP', tempfile.gettempdir())) / 'javdb-cli-state'
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.environ['HOME'] = str(state)
    base = ['--host', 'main', '--log-level', 'error']
    try:
        auth = invoke(cli, base, ['auth', 'check', '--json'], timeout=30)
    except subprocess.TimeoutExpired:
        print('auth_check_timeout; stopped without changes')
        return 2
    if auth.returncode:
        username = os.environ.get('JAVDB_USERNAME', '')
        password = os.environ.get('JAVDB_PASSWORD', '')
        if not username or not password:
            print('JavDB account secrets unavailable; no changes made')
            return 2
        with tempfile.TemporaryDirectory(dir=str(state)) as tmp:
            credential_file = pathlib.Path(tmp) / 'credentials.json'
            credential_file.write_text(json.dumps({'username': username, 'password': password}), encoding='utf-8')
            os.chmod(credential_file, 0o600)
            try:
                login = invoke(cli, base, ['auth', 'login', '--ocr', '--json',
                                           '--credentials-file', str(credential_file)], timeout=180)
            except subprocess.TimeoutExpired:
                print('login_timeout; stopped without changes')
                return 2
        try:
            auth = invoke(cli, base, ['auth', 'check', '--json'], timeout=30)
        except subprocess.TimeoutExpired:
            print('post_login_check_timeout; stopped without changes')
            return 2
        if login.returncode or auth.returncode:
            print('sign_in_failed_or_captcha_requires_manual_action; stopped without changes')
            return 2
    exact = has_magnets = blocked = errors = 0
    categories = {}
    for row in target:
        code = row.get('code', '').strip().upper()
        if not CODE_RE.fullmatch(code):
            categories['invalid_code'] = categories.get('invalid_code', 0) + 1
            errors += 1
            continue
        try:
            result = invoke(cli, base, ['search', code, '--zone', 'all', '--limit', '5',
                                        '--magnets', '0', '--json'], timeout=75)
        except subprocess.TimeoutExpired:
            categories['search_timeout'] = categories.get('search_timeout', 0) + 1
            errors += 1
            continue
        if result.returncode:
            text = (result.stdout + ' ' + result.stderr).lower()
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
            candidates = payload.get('movies', [])
            movie = next((item for item in candidates
                          if item.get('number', item.get('code', '')).strip().upper() == code), None)
        except Exception:
            categories['invalid_json'] = categories.get('invalid_json', 0) + 1
            errors += 1
            continue
        if movie is None:
            categories['no_exact_match'] = categories.get('no_exact_match', 0) + 1
            continue
        exact += 1
        has_magnets += bool(movie.get('magnets'))
    print('checked=%d exact_matches=%d exact_matches_with_magnets=%d blocked_or_auth=%d errors=%d categories=%s' %
          (len(target), exact, has_magnets, blocked, errors,
           ','.join('%s:%d' % (key, categories[key]) for key in sorted(categories)) or 'none'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

#!/usr/bin/env python3
"""Bounded, read-only JavDB magnet probe using the current signed CLI."""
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


def run_cli(binary, args, timeout=70):
    return subprocess.run([binary, *args], stdin=subprocess.DEVNULL,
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
        db = json.loads(DATA.read_text(encoding='utf-8-sig'))
    except Exception as exc:
        print('catalog unreadable: ' + type(exc).__name__)
        return 2
    rows = db.get('items', [])
    missing = [x for x in rows if not (x.get('link') or x.get('links'))]
    requested = list(dict.fromkeys(x.strip().upper() for x in a.codes.split(',') if x.strip()))
    source = rows if a.verify_only and requested else missing
    target = ([x for code in requested for x in source if x.get('code', '').strip().upper() == code]
              if requested else source[a.start:a.start + a.limit])
    present = {x.get('code', '').strip().upper() for x in target}
    absent = [x for x in requested if x not in present]
    print('items=%d missing=%d requested_codes=%d start=%d batch=%d absent=%d forced_search=%s' %
          (len(rows), len(missing), len(requested), a.start, len(target), len(absent),
           bool(a.verify_only and requested)))
    if absent:
        print('requested_codes_not_found=' + ','.join(absent))
    cli = os.environ.get('JAVDB_BIN') or shutil.which('javdb')
    if not cli:
        print('javdb CLI unavailable')
        return 2
    # Isolate signed account/device/cache state within this ephemeral Actions job.
    state = pathlib.Path(os.environ.get('RUNNER_TEMP', tempfile.gettempdir())) / 'javdb-cli-state'
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.environ['HOME'] = str(state)
    common = ['--host', 'main', '--log-level', 'error']
    try:
        auth = run_cli(cli, [*common, 'auth', 'check', '--json'], 30)
    except subprocess.TimeoutExpired:
        print('auth_check_timeout; stopped without changes')
        return 2
    if auth.returncode:
        username = os.environ.get('JAVDB_USERNAME', '')
        password = os.environ.get('JAVDB_PASSWORD', '')
        if not username or not password:
            print('JAVDB_USERNAME/JAVDB_PASSWORD Secrets unavailable')
            return 2
        try:
            with tempfile.TemporaryDirectory(dir=str(state)) as tmp:
                credentials = pathlib.Path(tmp) / 'credentials.json'
                credentials.write_text(json.dumps({'username': username, 'password': password}), encoding='utf-8')
                os.chmod(credentials, 0o600)
                login = run_cli(cli, [*common, 'auth', 'login', '--ocr', '--json',
                                      '--credentials-file', str(credentials)], 180)
        except subprocess.TimeoutExpired:
            print('login_timeout; stopped without changes')
            return 2
        try:
            auth = run_cli(cli, [*common, 'auth', 'check', '--json'], 30)
        except subprocess.TimeoutExpired:
            print('post_login_check_timeout; stopped without changes')
            return 2
        if login.returncode or auth.returncode:
            print('sign_in_failed_or_captcha_requires_manual_action; stopped without changes')
            return 2
    exact = has_magnets = blocked = errors = 0
    categories = {}
    for movie in target:
        code = movie.get('code', '').strip().upper()
        if not CODE_RE.fullmatch(code):
            categories['invalid_code'] = categories.get('invalid_code', 0) + 1
            errors += 1
            continue
        try:
            result = run_cli(cli, [*common, 'search', code, '--zone', 'all', '--limit', '5',
                                   '--magnets', '0', '--json'], 75)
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
            found = next((x for x in candidates
                          if x.get('number', x.get('code', '')).strip().upper() == code), None)
        except Exception:
            categories['invalid_json'] = categories.get('invalid_json', 0) + 1
            errors += 1
            continue
        if found is None:
            categories['no_exact_match'] = categories.get('no_exact_match', 0) + 1
            continue
        exact += 1
        has_magnets += bool(found.get('magnets'))
    print('checked=%d exact_matches=%d exact_matches_with_magnets=%d blocked_or_auth=%d errors=%d categories=%s' %
          (len(target), exact, has_magnets, blocked, errors,
           ','.join('%s:%d' % (key, categories[key]) for key in sorted(categories)) or 'none'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

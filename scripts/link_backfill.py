#!/usr/bin/env python3
"""Bounded read-only JavDB magnet audit using the current signed CLI."""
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
    return subprocess.run([cli, *base, *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--limit',type=int,default=5);ap.add_argument('--start',type=int,default=0);ap.add_argument('--codes',default='');ap.add_argument('--verify-only',action='store_true');a=ap.parse_args()
    if not 1<=a.limit<=25 or a.start<0:print('invalid bounded inputs');return 2
    try:catalog=json.loads(DATA.read_text(encoding='utf-8-sig'))
    except Exception as exc:print('catalog unreadable: '+type(exc).__name__);return 2
    rows=catalog.get('items',[]);missing=[x for x in rows if not(x.get('link') or x.get('links'))];requested=list(dict.fromkeys(c.strip().upper() for c in a.codes.split(',') if c.strip()));source=rows if a.verify_only and requested else missing;target=[x for code in requested for x in source if x.get('code','').strip().upper()==code] if requested else source[a.start:a.start+a.limit];found_codes={x.get('code','').strip().upper() for x in target};absent=[c for c in requested if c not in found_codes]
    print('items=%d missing=%d requested_codes=%d start=%d batch=%d absent=%d forced_search=%s'%(len(rows),len(missing),len(requested),a.start,len(target),len(absent),bool(a.verify_only and requested)))
    if absent:print('requested_codes_not_found='+','.join(absent))
    cli=os.environ.get('JAVDB_BIN') or shutil.which('javdb')
    if not cli:print('javdb CLI unavailable');return 2
    state=pathlib.Path(os.environ.get('RUNNER_TEMP',tempfile.gettempdir()))/'javdb-cli-home';state.mkdir(mode=0o700,parents=True,exist_ok=True);os.environ['HOME']=str(state);base=['--host','main','--log-level','error']
    if os.environ.get('JAVDB_LOGIN_CHALLENGE_FILE'):
        try:challenge=json.loads(pathlib.Path(os.environ['JAVDB_LOGIN_CHALLENGE_FILE']).read_text())
        except Exception:print('saved captcha challenge is unavailable');return 2
        answer=os.environ.get('JAVDB_CAPTCHA_ANSWER','').strip();user=os.environ.get('JAVDB_USERNAME','');password=os.environ.get('JAVDB_PASSWORD','')
        if not all([answer,user,password,challenge.get('id'),challenge.get('host'),challenge.get('key')]):print('captcha completion values missing');return 2
        common=['--host','main','--log-level','error']
        try:
            with tempfile.TemporaryDirectory(dir=str(state)) as td:
                cred=pathlib.Path(td)/'credentials.json';cred.write_text(json.dumps({'username':user,'password':password}));os.chmod(cred,0o600)
                done=invoke(cli,common,['auth','login','--json','--challenge',challenge['id'],'--captcha',answer,'--credentials-file',str(cred)],60)
        except subprocess.TimeoutExpired:print('captcha submission timed out');return 2
        if done.returncode or invoke(cli,common,['auth','check','--json'],30).returncode:print('captcha submission failed; no catalog changes');return 2
    else:
        try:auth=invoke(cli,base,['auth','check','--json'],30)
        except subprocess.TimeoutExpired:print('auth check timed out');return 2
        if auth.returncode:
            user=os.environ.get('JAVDB_USERNAME','');password=os.environ.get('JAVDB_PASSWORD','')
            if not user or not password:print('JavDB account credentials unavailable');return 2
            try:
                with tempfile.TemporaryDirectory(dir=str(state)) as td:
                    cred=pathlib.Path(td)/'credentials.json';cred.write_text(json.dumps({'username':user,'password':password}));os.chmod(cred,0o600)
                    result=invoke(cli,base,['auth','login','--json','--credentials-file',str(cred)],60)
            except subprocess.TimeoutExpired:print('login challenge request timed out');return 2
            try:prepared=json.loads(result.stdout.strip().splitlines()[-1])
            except Exception:prepared={}
            if result.returncode or prepared.get('status')!='captcha_required':print('JavDB login failed before a resumable captcha challenge');return 2
            try:
                state_dir=pathlib.Path.home()/'.javdb-cli'/'login-challenges';state_dir.mkdir(mode=0o700,parents=True,exist_ok=True)
                challenge_file=state_dir/(prepared['challenge_id']+'.json');challenge=json.loads(challenge_file.read_text());image=pathlib.Path(prepared['image_path'])
                if not image.is_file():raise FileNotFoundError()
            except Exception:print('captcha challenge could not be saved for resume');return 2
            artifact=pathlib.Path(os.environ.get('RUNNER_TEMP',tempfile.gettempdir()))/'javdb-captcha.png';artifact.write_bytes(image.read_bytes());os.chmod(artifact,0o600)
            print('captcha_required; stage=prepare; challenge_id='+prepared['challenge_id'])
            print('challenge_artifact=javdb-captcha.png; answer is never logged')
            return 0
    exact=has_magnets=blocked=errors=0;categories={}
    for row in target:
        code=row.get('code','').strip().upper()
        if not CODE_RE.fullmatch(code):categories['invalid_code']=categories.get('invalid_code',0)+1;errors+=1;continue
        try:result=invoke(cli,base,['search',code,'--zone','all','--limit','5','--magnets','0','--json'],75)
        except subprocess.TimeoutExpired:categories['search_timeout']=categories.get('search_timeout',0)+1;errors+=1;continue
        if result.returncode:
            text=(result.stdout+' '+result.stderr).lower();kind='challenge' if 'challenge' in text or '403' in text else 'authentication' if 'authentication' in text or 'login' in text or '401' in text else 'captcha' if 'captcha' in text else 'rate_limited' if '429' in text or 'rate limit' in text else 'search_error';categories[kind]=categories.get(kind,0)+1;blocked+=kind in ('challenge','authentication','captcha','rate_limited');errors+=kind=='search_error';continue
        try:payload=json.loads(result.stdout.strip().splitlines()[-1]);movies=payload.get('movies',[]);movie=next((m for m in movies if m.get('number',m.get('code','')).strip().upper()==code),None)
        except Exception:categories['invalid_json']=categories.get('invalid_json',0)+1;errors+=1;continue
        if movie is None:categories['no_exact_match']=categories.get('no_exact_match',0)+1;continue
        exact+=1;has_magnets+=bool(movie.get('magnets'))
    print('checked=%d exact_matches=%d exact_matches_with_magnets=%d blocked_or_auth=%d errors=%d categories=%s'%(len(target),exact,has_magnets,blocked,errors,','.join('%s:%d'%(k,categories[k]) for k in sorted(categories)) or 'none'));return 0
if __name__=='__main__':raise SystemExit(main())
"""Compare candidate against HEAD before the workflow can publish it."""
import json
import subprocess
from pathlib import Path


def catalog(data):
    rows = data['items']
    result = {}
    for row in rows:
        key = row['code'].strip().casefold()
        if not key or key in result:
            raise ValueError('Empty or duplicate code')
        links = row.get('links', [])
        if not isinstance(links, list) or not all(isinstance(v, str) for v in links):
            raise ValueError('Invalid links array')
        result[key] = set(filter(None, links + [row.get('link')]))
    if not result:
        raise ValueError('Empty catalog')
    return result


def check(old, new):
    before, after = catalog(old), catalog(new)
    if not before.keys() <= after.keys():
        raise ValueError('Lost records')
    if any(not links <= after[key] for key, links in before.items()):
        raise ValueError('Lost links')
    count = sum(map(bool, after.values()))
    print(f"总数 {len(after)}；新增 {len(after)-len(before)}；有链接 {count}；缺链接 {len(after)-count}；补空 {sum(not v and bool(after[k]) for k,v in before.items())}")


if __name__ == '__main__':
    path = 'data/movies.json'
    check(json.loads(subprocess.check_output(['git', 'show', 'HEAD:'+path])),
          json.loads(Path(path).read_bytes()))

import assert from 'node:assert/strict';
import {readFile, writeFile, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {pathToFileURL} from 'node:url';

const source = new URL('../functions/api/[[path]].js', import.meta.url);
const copy = join(tmpdir(), `tx-av-api-${process.pid}.mjs`);
await writeFile(copy, await readFile(source));
const {onRequest} = await import(pathToFileURL(copy));
await rm(copy);

class MemoryKV {
  constructor(values = {}) { this.values = new Map(Object.entries(values)); }
  async get(key, type) {
    const value = this.values.get(key);
    if (value === undefined) return null;
    return type === 'json' ? JSON.parse(value) : value;
  }
  async put(key, value) { this.values.set(key, String(value)); }
  async delete(key) { this.values.delete(key); }
  async list({prefix = ''} = {}) {
    return {keys: [...this.values.keys()].filter(k => k.startsWith(prefix)).sort().map(name => ({name})), list_complete: true};
  }
}

async function call(kv, path, init) {
  const request = new Request(`https://example.test${path}`, init);
  const response = await onRequest({request, env: {LTX_KV: kv}});
  return {status: response.status, body: await response.json()};
}

const id = 'ed2k-de77e4e1e08f9f4af8cec99b892e9db0';
const link = 'ed2k://|file|SSIS-182.mp4|8307947754|DE77E4E1E08F9F4AF8CEC99B892E9DB0|/';
const approved = {id, code: 'SSIS-182', link, title: 'SSIS-182.mp4', status: 'approved', created_at: '2026-12-31T07:17:39.413Z'};

// An old/incomplete index must rebuild from published markers.
{
  const kv = new MemoryKV({
    [`submission:${id}`]: JSON.stringify(approved),
    [`published:SSIS-182:${id}`]: '1',
    'index:published-links:v1': JSON.stringify({version: 1, items: []}),
  });
  const result = await call(kv, '/api/library-links');
  assert.equal(result.status, 200);
  assert.deepEqual(result.body.data.items, [approved].map(({id, code, link, created_at}) => ({id, code, link, created_at})));
  const index = JSON.parse(kv.values.get('index:published-links:v1'));
  assert.equal(typeof index.built_at, 'number');
}

// Re-submitting an approved orphan repairs its marker, invalidates the index,
// and returns the link so the submitting browser can display it immediately.
{
  const kv = new MemoryKV({
    [`submission:${id}`]: JSON.stringify(approved),
    'index:published-links:v1': JSON.stringify({version: 1, built_at: Date.now(), items: []}),
  });
  const result = await call(kv, '/api/submissions', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({links: [link], client: 'test'}),
  });
  assert.equal(result.status, 200);
  assert.equal(result.body.data.known, 1);
  assert.equal(result.body.data.items[0].code, 'SSIS-182');
  assert.equal(kv.values.get(`published:SSIS-182:${id}`), '1');
  assert.equal(kv.values.has('index:published-links:v1'), false);
}

// New submissions store the source record before its marker and invalidate
// any aggregate cache instead of doing a racy read-modify-write.
{
  const kv = new MemoryKV({'index:published-links:v1': JSON.stringify({version: 1, built_at: Date.now(), items: []})});
  const result = await call(kv, '/api/submissions', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({links: [link], client: 'test'}),
  });
  assert.equal(result.status, 200);
  assert.equal(result.body.data.approved, 1);
  assert.equal(JSON.parse(kv.values.get(`submission:${id}`)).status, 'approved');
  assert.equal(kv.values.get(`published:SSIS-182:${id}`), '1');
  assert.equal(kv.values.has('index:published-links:v1'), false);
}

console.log('published link regression tests passed');

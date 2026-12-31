import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';

const script = await readFile(new URL('../js/submission-refresh.js', import.meta.url), 'utf8');
const middleware = await readFile(new URL('../functions/_middleware.js', import.meta.url), 'utf8');
const local = {id: 'ed2k-local', code: 'LOCAL-001', link: 'ed2k://local'};
const remote = {id: 'bt-remote', code: 'REMOTE-001', link: 'magnet:?remote'};
const submitted = {id: 'ed2k-new', code: 'NEW-001', link: 'ed2k://new'};
const storage = new Map([['ltx.libraryLinks.v1', JSON.stringify({items: [local]})]]);
let reloads = 0;

const context = {
  window: {fetch: async (input) => {
    const path = new URL(typeof input === 'string' ? input : input.url, 'https://example.test/').pathname;
    const body = path === '/api/library-links'
      ? {ok: true, data: {items: [remote]}}
      : {ok: true, data: {items: [submitted]}};
    return Response.json(body);
  }},
  location: {href: 'https://example.test/', origin: 'https://example.test', reload: () => { reloads++; }},
  localStorage: {getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value)},
  setTimeout: fn => { fn(); return 1; },
  URL, Response, Headers, JSON,
};
vm.runInNewContext(script, context);

const library = await (await context.window.fetch('/api/library-links')).json();
assert.deepEqual(JSON.parse(JSON.stringify(library.data.items)), [local, remote]);
await context.window.fetch('/api/submissions', {method: 'POST'});
assert.deepEqual(JSON.parse(storage.get('ltx.libraryLinks.v1')).items, [local, remote, submitted]);
assert.equal(reloads, 1);
assert.ok(middleware.includes("e.prepend('<script src=\"/js/submission-refresh.js\"></script>',{html:true})"));
console.log('submission refresh regression tests passed');

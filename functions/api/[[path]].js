/**
 * Jasna-LTX API —— Cloudflare Pages Functions（同域 /api/*）
 * 数据存 KV 绑定 LTX_KV
 */
const CORS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET,POST,OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type,Authorization',
  'Access-Control-Max-Age': '86400',
};

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': 'no-store',
      ...CORS,
    },
  });
}

function err(reason, status = 400, extra) {
  return json(Object.assign({ ok: false, reason }, extra || {}), status);
}

async function readJSON(request) {
  try {
    return await request.json();
  } catch (e) {
    return {};
  }
}

function str(v, max) {
  return String(v == null ? '' : v).trim().slice(0, max || 2000);
}

async function listKeys(KV, prefix) {
  const out = [];
  let cursor = null;
  for (let i = 0; i < 20; i++) {
    const page = await KV.list(cursor ? { prefix, cursor } : { prefix });
    for (const k of page.keys) out.push(k.name);
    if (page.list_complete) break;
    cursor = page.cursor;
  }
  return out;
}

async function listItems(KV, prefix) {
  const keys = await listKeys(KV, prefix);
  const items = [];
  for (const k of keys) {
    const v = await KV.get(k, 'json');
    if (v) items.push(v);
  }
  return items;
}

const PUBLISHED_INDEX = 'index:published-links:v1';
const PUBLISHED_INDEX_MAX_AGE = 5 * 60 * 1000;

function publicLink(item) {
  return item && item.status === 'approved' ? {
    id: String(item.id || ''), code: String(item.code || '').toUpperCase(),
    link: String(item.link || ''), created_at: item.created_at || ''
  } : null;
}

async function publishedLinks(KV) {
  const cached = await KV.get(PUBLISHED_INDEX, 'json');
  if (cached && cached.version === 1 && Array.isArray(cached.items)
      && Number.isFinite(cached.built_at)
      && Date.now() - cached.built_at < PUBLISHED_INDEX_MAX_AGE) return cached.items;
  const items = [];
  for (const key of await listKeys(KV, 'published:')) {
    const parts = key.slice(10).split(':');
    if (parts.length !== 2) continue;
    const row = publicLink(await KV.get('submission:' + parts[1], 'json'));
    if (row) items.push(row);
  }
  items.sort((a, b) => String(a.created_at).localeCompare(String(b.created_at)));
  await KV.put(PUBLISHED_INDEX, JSON.stringify({ version: 1, built_at: Date.now(), items }));
  return items;
}

async function markPublished(KV, item) {
  const row = publicLink(item);
  if (!row) return null;
  await KV.put('published:' + row.code + ':' + row.id, '1');
  return row;
}

export async function onRequest(context) {
  const { request, env } = context;
  const url = new URL(request.url);
  let path = url.pathname;
  if (path.length > 1) path = path.replace(/\/+$/, '');
  const method = request.method;

  if (method === 'OPTIONS') return new Response(null, { status: 204, headers: CORS });

  const KV = env && env.LTX_KV;
  if (!KV) return err('kv binding missing', 500);

  try {
    if (path === '/api/status' && method === 'GET') {
      const c = await listKeys(KV, 'comment:');
      const s = await listKeys(KV, 'submission:');
      const f = await listKeys(KV, 'feedback:');
      return json({
        ok: true,
        status: 'ok',
        data: {
          comments: c.length,
          submissions: s.length,
          feedback: f.length,
          updated_at: new Date().toISOString(),
          backend: 'pages-functions',
        },
      });
    }

    if (path === '/api/comments' && method === 'GET') {
      const code = str(url.searchParams.get('code') || url.searchParams.get('movie')
      || url.searchParams.get('id') || '', 64).toUpperCase();
      const client = str(url.searchParams.get('client'), 128);
      if (!code) return err('missing code');
      const items = await listItems(KV, 'comment:' + code + ':');
      items.sort((a, b) => Number(a.id) - Number(b.id));
      const out = items.map((v) => {
        const liked = Array.isArray(v.liked) ? v.liked : [];
        return Object.assign({}, v, {
          likes: liked.length,
          liked: client ? liked.indexOf(client) !== -1 : false,
          mine: client ? v.client === client : false,
        });
      });
      return json({ ok: true, data: { items: out } });
    }

    if (path === '/api/comments' && method === 'POST') {
      const b = await readJSON(request);
      const code = str(b.code || b.movie || b.id || '', 64).toUpperCase();
      const body = str(b.body, 1000);
      const client = str(b.client, 128) || 'anon';
      if (!code || !body) return err('missing code or body');

      const cdKey = 'cooldown:' + client;
      const last = await KV.get(cdKey);
      if (last) {
        const left = 60000 - (Date.now() - Number(last));
        if (left > 0) {
          const sec = Math.ceil(left / 1000);
          return err('cooldown', 429, { retryAfter: sec, retry_after: sec });
        }
      }

      const id = Date.now();
      const item = {
        id, code, body, client,
        likes: 0, liked: [],
        created_at: new Date().toISOString(),
        hp: str(b.hp, 200),
      };
      await KV.put('comment:' + code + ':' + id, JSON.stringify(item));
      await KV.put('idx:comment:' + id, 'comment:' + code + ':' + id);
      await KV.put(cdKey, String(Date.now()), { expirationTtl: 120 });
      return json({ ok: true, data: { item: Object.assign({}, item, { liked: false, mine: true }) } });
    }

    if (path === '/api/comments/like' && method === 'POST') {
      const b = await readJSON(request);
      const id = str(b.id, 40);
      const client = str(b.client, 128) || 'anon';
      if (!id) return err('missing id');
      const fullKey = await KV.get('idx:comment:' + id);
      if (!fullKey) return err('gone', 404);
      const item = await KV.get(fullKey, 'json');
      if (!item) return err('gone', 404);
      const liked = Array.isArray(item.liked) ? item.liked.slice() : [];
      const i = liked.indexOf(client);
      if (!!b.like && i === -1) liked.push(client);
      if (!b.like && i !== -1) liked.splice(i, 1);
      item.liked = liked;
      item.likes = liked.length;
      await KV.put(fullKey, JSON.stringify(item));
      return json({ ok: true, data: { id: item.id, likes: item.likes, liked: liked.indexOf(client) !== -1 } });
    }

    if (path === '/api/comments/delete' && method === 'POST') {
      const b = await readJSON(request);
      const id = str(b.id, 40);
      const client = str(b.client, 128);
      if (!id) return err('missing id');
      if (!client) return err('missing client', 401);
      const idxKey = 'idx:comment:' + id;
      const fullKey = await KV.get(idxKey);
      if (!fullKey) return err('gone', 404);
      const item = await KV.get(fullKey, 'json');
      if (!item) return err('gone', 404);
      if (item.client !== client) return err('forbidden', 401);
      await KV.delete(fullKey);
      await KV.delete(idxKey);
      return json({ ok: true, data: { deleted: true, id: item.id } });
    }

    if (path === '/api/library-links' && method === 'GET') {
      return json({ok:true,data:{items:await publishedLinks(KV)}});
    }
    if (path === '/api/submissions' && method === 'GET') {
      const blocked=(await listKeys(KV,'block:')).map(k=>({voter:k.slice(6),ignored:0}));
      const items=[];
      for(const row of await listItems(KV,'submission:')){
        if(row.status!=='pending')continue;
        const voter=row.client||'anon',block=blocked.find(x=>x.voter===voter);
        if(block){block.ignored++;continue;}
        items.push({...row,key:String(row.id),voter});
      }
      return json({ok:true,data:{items,blocked}});
    }
    if (path === '/api/submissions' && method === 'POST') {
      const b=await readJSON(request);
      if(!b)return err('invalid body');
      const rows=Array.isArray(b)?b:b.links??b.items??b.list??[b];
      if(!Array.isArray(rows)||!rows.length||rows.length>200)return err('invalid count');
      const client=str(b.client,128)||'anon';
      if(await KV.get('block:'+client))return err('blocked',403);
      const ids=[],added=[],unrecognized=[],seen=new Set();let known=0;
      for(const row of rows){
        const link=typeof row==='string'?row.trim():String(row?.link??'').trim();
        let name='',identity='';
        if(link.length<=4096&&!/[\x00-\x1f<>"`]/.test(link)){
          const file=/^ed2k:\/\/\|file\|([^|]+)\|([1-9]\d*)\|([a-f0-9]{32})\|\/$/i.exec(link);
          if(file){try{name=decodeURIComponent(file[1]);identity='ed2k-'+file[3].toLowerCase()}catch{}}
          else if(/^magnet:\?/i.test(link)){
            const q=new URLSearchParams(link.slice(8)),xt=q.get('xt')||'';
            if(/^urn:btih:(?:[0-9a-f]{40}|[a-z2-7]{32})$/i.test(xt)){name=q.get('dn')||'';identity='bt-'+xt.slice(9).toLowerCase()}
          }
        }
        const match=/(?:^|[^a-z0-9])((?=[a-z0-9]{2,10}[-_ ]?\d{2,7}(?![a-z0-9]))(?=[a-z0-9]*[a-z])[a-z0-9]{2,10})[-_ ]?(\d{2,7})(?![a-z0-9])/i.exec(name);
        const code=String(row?.code||row?.value||(match?match[1]+'-'+match[2]:'')).trim().toUpperCase();
        if(!identity||! /^[A-Z0-9]{2,10}(?:-[A-Z0-9]{1,10}){1,3}$/.test(code)){unrecognized.push(link.slice(0,4096));continue;}
        const id=identity;
        if(seen.has(id)){known++;continue;}
        seen.add(id);
        const existing=await KV.get('submission:'+id,'json');
        if(existing){
          known++;
          const published=await markPublished(KV,existing);
          if(published)added.push(published);
          continue;
        }
        const item={id,code,link,title:str(row?.title||name,300),note:str(row?.note,500),client,status:'approved',created_at:new Date().toISOString()};
        await KV.put('submission:'+id,JSON.stringify(item));
        const published=await markPublished(KV,item);
        if(published)added.push(published);
        ids.push(id);
      }
      if(added.length)await KV.delete(PUBLISHED_INDEX);
      return json({ok:true,data:{ids,items:added,queued:0,approved:ids.length,known,unrecognized}});
    }
    if(path==='/api/submissions/review'&&method==='POST'){
      const body=await readJSON(request),actions=body?.actions;
      if(!Array.isArray(actions)||!actions.length||actions.length>200||actions.some(x=>!x||!['approve','reject'].includes(x.action)||! /^(?:\d{1,20}|ed2k-[a-f0-9]{32}|bt-[a-z0-9]{32,40})$/.test(String(x.key))))return err('invalid review');
      const reviewed=[];
      for(const {key,action} of actions){
        const k='submission:'+key,item=await KV.get(k,'json');
        if(!item||item.status!=='pending')continue;
        if(action==='approve'&&(!/^(?:ed2k:\/\/\|file\||magnet:\?)/i.test(item.link)||! /^[A-Z0-9-]{3,42}$/.test(item.code)))return err('invalid link');
        item.status=action==='approve'?'approved':'rejected';await KV.put(k,JSON.stringify(item));
        if(item.status==='approved')await markPublished(KV,item);
        else await KV.delete('published:'+item.code+':'+key);
        reviewed.push(key);
      }
      if(reviewed.length)await KV.delete(PUBLISHED_INDEX);
      return json({ok:true,data:{reviewed}});
    }

    if (path === '/api/submissions/block' && method === 'POST') {
      const b = await readJSON(request);
      const voter = str(b.voter || b.client, 128);
      if (!voter) return err('missing voter');
      const blocked = b.blocked === undefined ? true : !!b.blocked;
      if (blocked) await KV.put('block:' + voter, '1', { expirationTtl: 2592000 });
      else await KV.delete('block:' + voter);
      return json({ ok: true, data: { voter, blocked } });
    }

    if (path === '/api/feedback' && method === 'GET') {
      const items = await listItems(KV, 'feedback:');
      items.sort((a, b) => Number(a.id) - Number(b.id));
      return json({ ok: true, data: { items } });
    }

    if (path === '/api/feedback' && method === 'POST') {
      const b = await readJSON(request);
      const body = str(b.body || b.message || b.content, 2000);
      const client = str(b.client, 128) || 'anon';
      if (!body) return err('missing body');
      const id = Date.now();
      const item = {
        id,
        kind: str(b.kind || b.type, 40) || 'feedback',
        body,
        contact: str(b.contact, 200),
        client,
        status: 'new',
        created_at: new Date().toISOString(),
      };
      await KV.put('feedback:' + id, JSON.stringify(item));
      return json({ ok: true, data: { item } });
    }

    if (path === '/api/feedback/review' && method === 'POST') {
      const b = await readJSON(request);
      const actions = Array.isArray(b.actions) ? b.actions : [];
      const done = [];
      for (const a of actions.slice(0, 50)) {
        const id = str(a && (a.id || a.key), 40);
        if (!id) continue;
        const key = 'feedback:' + id;
        const item = await KV.get(key, 'json');
        if (!item) { done.push({ id, status: 'gone' }); continue; }
        const action = str(a.action, 20) || 'keep';
        if (action === 'delete') {
          await KV.delete(key);
          done.push({ id, status: 'deleted' });
        } else {
          item.status = action === 'approve' ? 'approved' : action === 'reject' ? 'rejected' : 'reviewed';
          item.reviewed_at = new Date().toISOString();
          await KV.put(key, JSON.stringify(item));
          done.push({ id, status: item.status });
        }
      }
      return json({ ok: true, data: { reviewed: done.length, results: done } });
    }

    if (path === '/api/verify' && method === 'POST') {
      return json({ ok: true, data: { items: [{ success: true }] } });
    }

    if (path === '/api/evidence' && method === 'GET') {
      const b64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==';
      const bin = atob(b64);
      const arr = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
      return new Response(arr, {
        headers: { 'Content-Type': 'image/png', 'Cache-Control': 'public, max-age=86400', ...CORS },
      });
    }

    if (path === '/api/export' && method === 'GET') {
      const c = await listKeys(KV, 'comment:');
      return json({ ok: true, data: { comments: c.length } });
    }

    if (path.indexOf('/api/v2/') === 0) {
      if (path === '/api/v2/app/version') return json({ ok: true, version: 'v4.6.0' });
      return json({ ok: true, data: {} });
    }

    return err('not found', 404);
  } catch (e) {
    return err('server error', 500);
  }
}

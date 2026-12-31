import {page} from './_accounts/view.js';
const enc=new TextEncoder(), hex=b=>Array.from(new Uint8Array(b),v=>v.toString(16).padStart(2,'0')).join('');
const random=()=>hex(crypto.getRandomValues(new Uint8Array(32)));
const digest=async s=>hex(await crypto.subtle.digest('SHA-256',enc.encode(s)));
function equal(a,b){let d=a.length^b.length;for(let i=0;i<a.length;i++)d|=a.charCodeAt(i)^b.charCodeAt(i);return !d}
async function hash(pass,salt=random()){
 const key=await crypto.subtle.importKey('raw',enc.encode(pass),'PBKDF2',false,['deriveBits']);
 const bits=await crypto.subtle.deriveBits({name:'PBKDF2',hash:'SHA-256',salt:enc.encode(salt),iterations:100000},key,256);
 return salt+':'+hex(bits);
}
const json=(error='',status=200,data={})=>Response.json({ok:!error,error,...data},{status});
const cookie=(v='',age=0)=>`__Host-jasna=${v}; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=${age}`;
function signed(v,age){const r=json();r.headers.set('Set-Cookie',cookie(v,age));return r}
const day=86400000;
const isPublicAsset=p=>p==='/'||p==='/favicon.ico'||/^\/(?:data|js|css|tv|xdown|dl|images?|assets)(?:\/|$)/i.test(p)||/\.(?:css|js|json|png|jpe?g|gif|svg|webp|ico|woff2?|ttf)$/i.test(p);
async function route({request:r,env,next}){
 const db=env.AUTH_DB, u=new URL(r.url),p=u.pathname,now=Date.now();
 if(!db)return json('请先配置 AUTH_DB',503);
 const sql=(q,...args)=>args.length?db.prepare(q).bind(...args):db.prepare(q);
 const post=r.method==='POST';
 if(!['GET','HEAD'].includes(r.method)&&r.headers.get('Origin')!==u.origin)return json('来源不正确',403);
 const raw=r.headers.get('Cookie')?.match(/(?:^|;\s*)__Host-jasna=([0-9a-f]{64})(?:;|$)/)?.[1];
 const token=raw?await digest(raw):'';
 const me=token?await sql('SELECT m.* FROM sessions s JOIN members m ON m.id=s.user_id AND m.rev=s.rev WHERE s.token=? AND s.until_ms>? AND m.disabled=0 AND (m.expires IS NULL OR m.expires>?)',token,now,now).first():null;
 if(p==='/account'&&!post)return page(me,!!(await sql('SELECT id FROM members WHERE admin=1').first()));
 if(p==='/api/favorites'){
  if(!me)return json('请登录',401);
  if(r.method==='GET'){
   const read=()=>sql('SELECT kind,item_key FROM favorites WHERE user_id=? ORDER BY added_at',me.id).all();
   let rows;try{rows=await read()}catch(err){if(!/no such table: (?:main\.)?favorites/i.test(err.message))throw err;await sql("CREATE TABLE IF NOT EXISTS favorites(user_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,kind TEXT NOT NULL CHECK(kind IN ('movie','actor')),item_key TEXT NOT NULL,display_name TEXT NOT NULL,added_at INTEGER NOT NULL,PRIMARY KEY(user_id,kind,item_key));").run();rows=await read()}
   return json('',200,{owner:me.id,name:me.name,items:rows.results});
  }
  if(!post)return json('请刷新页面',405);
  if(!r.headers.get('Content-Type')?.startsWith('application/json')||Number(r.headers.get('Content-Length'))>50000)return json('格式错误',400);
  const body=await r.json().catch(()=>null);if(body?.owner!==me.id)return json('请刷新账号',409);
  if(!Array.isArray(body.changes)||!body.changes.length||body.changes.length>40)return json('收藏数量错误',400);
  const batch=[];
  for(const op of body.changes){
   if(!Array.isArray(op))return json('格式错误',400);
   const [kind,key,on]=op;
   if(!['movie','actor'].includes(kind)||typeof key!=='string'||!key.trim()||key.length>160||/[\x00-\x1f\x7f]/.test(key)||typeof on!=='boolean')return json('无效收藏',400);
   batch.push(on?sql('INSERT OR IGNORE INTO favorites(user_id,kind,item_key,display_name,added_at) VALUES(?,?,?,?,?)',me.id,kind,key,key,now):sql('DELETE FROM favorites WHERE user_id=? AND kind=? AND item_key=?',me.id,kind,key));
  }
  await db.batch(batch);return json();
 }
 if(p==='/account/action'&&post){
  if(!r.headers.get('Content-Type')?.startsWith('application/json')||Number(r.headers.get('Content-Length'))>4096)return json('请求格式错误',400);
  const b=await r.json().catch(()=>null);if(!b||typeof b!=='object')return json('请求错误',400);
  const {action:a,name,password,id}=b;
  if(a==='logout'){if(token)await sql('DELETE FROM sessions WHERE token=?',token).run();return signed()}
  if(!me&&!['setup','login'].includes(a))return json('请先登录',401);
  if(!me?.admin&&!['setup','login','password'].includes(a))return json('需要管理员权限',403);
  if(['setup','login','password'].includes(a)){
   const bucket=await digest((r.headers.get('CF-Connecting-IP')||'local')+':'+Math.floor(now/600000));
   const hit=await sql('INSERT INTO attempts VALUES(?,1,?) ON CONFLICT(bucket) DO UPDATE SET n=n+1 RETURNING n',bucket,now+600000).first();
   if(hit.n>20)return json('尝试过多，请稍后再试',429);
   await sql('DELETE FROM attempts WHERE until_ms<=?',now).run();
  }
  if(['setup','login','create'].includes(a)&&(typeof name!=='string'||!/^[-a-zA-Z0-9_.\u4e00-\u9fff]{2,32}$/.test(name)))return json('用户名需为 2–32 位中文、字母、数字或 _ . -',400);
  if(['setup','login','create','reset','password'].includes(a)&&(typeof password!=='string'||password.length<12||password.length>128))return json('密码需为 12–128 位',400);
  if(a==='login'){
   const m=await sql('SELECT * FROM members WHERE name=?',name).first();
   const candidate=await hash(password,m?.password.split(':')[0]);
   if(!m||!equal(candidate,m.password)||m.disabled||(m.expires!==null&&m.expires<=now))return json('账号或密码错误，或账号不可用',401);
   const secret=random(),age=b.remember?30*86400:86400;
   await db.batch([sql('DELETE FROM sessions WHERE until_ms<=?',now),sql('INSERT INTO sessions VALUES(?,?,?,?)',await digest(secret),m.id,m.rev,now+age*1000)]);
   return signed(secret,age);
  }
  if(a==='setup'){
   if(!env.AUTH_SETUP||env.AUTH_SETUP.length<24||typeof b.key!=='string'||!equal(await digest(env.AUTH_SETUP),await digest(b.key)))return json('初始化密钥无效',403);
   const result=await sql('INSERT OR IGNORE INTO members(name,password,admin) SELECT ?,?,1 WHERE NOT EXISTS(SELECT 1 FROM members)',name,await hash(password)).run();
   return result.meta.changes?json():json('已初始化',409);
  }
  if(a==='password'){
   if(typeof b.old!=='string'||!equal(await hash(b.old,me.password.split(':')[0]),me.password))return json('原密码不正确',403);
   const updated=await sql('UPDATE members SET password=?,rev=rev+1 WHERE id=? AND rev=?',await hash(password),me.id,me.rev).run();return updated.meta.changes?signed():json('请重新登录',401);
  }
  if(a==='list')return json('',200,{users:(await sql('SELECT id,name,disabled,expires FROM members WHERE admin=0 ORDER BY id DESC').all()).results});
  let expires=null;
  if(a==='create'||a==='expiry'){
   if(b.date){expires=Date.parse(b.date+'T00:00:00+08:00')+day;if(!/^\d{4}-\d{2}-\d{2}$/.test(b.date)||!Number.isFinite(expires)||expires<=now)return json('到期日须为今天或以后',400)}
   if(a==='create'){const result=await sql('INSERT OR IGNORE INTO members(name,password,expires) VALUES(?,?,?)',name,await hash(password),expires).run();return result.meta.changes?json():json('用户名已存在',409)}
  }
  if(!Number.isSafeInteger(id))return json('请选择用户',400);
  let stmt;
  if(a==='delete')stmt=sql('DELETE FROM members WHERE id=? AND admin=0',id);
  if(a==='reset')stmt=sql('UPDATE members SET password=?,rev=rev+1 WHERE id=? AND admin=0',await hash(password),id);
  if(a==='expiry')stmt=sql('UPDATE members SET expires=?,rev=rev+1 WHERE id=? AND admin=0',expires,id);
  if(a==='disable'||a==='enable')stmt=sql('UPDATE members SET disabled=?,rev=rev+1 WHERE id=? AND admin=0',Number(a==='disable'),id);
  if(!stmt)return json('无效操作',400);
  return (await stmt.run()).meta.changes?json():json('不能操作该账号',404);
 }
 const restrictUpdate=response=>{
  if(me?.admin===1 || !response.headers.get('Content-Type')?.includes('text/html'))return response;
  return new HTMLRewriter().on('head',{element(e){e.append('<style>html body #xd-upd{display:none!important}</style>',{html:true})}}).transform(response);
 };
 if(!me){
  if(!p.startsWith('/api/')&&isPublicAsset(p))return restrictUpdate(await next());
  if(r.method==='GET'&&p==='/account')return next();
  return json('请登录',401);
 }
 if(p==='/api/library-links'&&r.method==='GET')return next();
 if(!me.admin&&p.startsWith('/api/')&&!['/api/status','/api/comments','/api/comments/like','/api/feedback','/api/submissions','/api/img','/api/img.js'].includes(p))return json('需要管理员权限',403);
 if(!me.admin&&['/api/feedback','/api/submissions'].includes(p)&&!post)return json('需要管理员权限',403);
 const response=restrictUpdate(await next());
 if(response.headers.get('Content-Type')?.includes('text/html')&&p!=='/account'){
  return new HTMLRewriter().on('head',{element(e){e.prepend('<script src="/js/submission-refresh.js"></script>',{html:true});e.append('<style>:root[data-theme="light"] .sort{background:#fff!important;border-color:#dce3ed!important;box-shadow:0 4px 16px #14233a18!important}:root[data-theme="light"] .sort .opt{background:#fff!important;color:#26354b!important}:root[data-theme="light"] .sort .opt:hover{background:#edf2f8!important;color:#182338!important}:root[data-theme="light"] .sort .opt.on{background:#f8e8ee!important;color:#9f2348!important}.jasna-bottom-actions{position:fixed;z-index:90;left:50%;bottom:calc(12px + env(safe-area-inset-bottom));transform:translateX(-50%);display:flex;gap:8px;align-items:center;padding:8px 12px;border:1px solid var(--line);border-radius:22px;background:var(--panel);box-shadow:0 8px 28px #0003}.jasna-bottom-actions button{width:40px;height:38px;padding:0;border-radius:50%;font-size:18px}.jasna-account-link{position:absolute;right:18px;top:50%;transform:translateY(-50%);z-index:120;display:grid;place-items:center;width:38px;height:38px;border-radius:50%;background:var(--panel);color:var(--text);border:1px solid var(--line-strong);text-decoration:none}.jasna-account-link svg{width:20px;height:20px}</style><script>addEventListener("DOMContentLoaded",()=>{const mount=()=>{document.querySelectorAll("#fav-sync,#fav-import").forEach(e=>e.remove());let tools=document.querySelector(".jasna-tools"),theme=document.querySelector("#jasna-theme"),pick=document.querySelector("#jasna-select");if(theme){theme.textContent=document.documentElement.dataset.theme==="light"?"☾":"☀";theme.title="切换明暗模式";theme.setAttribute("aria-label","切换明暗模式")}if(tools&&(theme||pick)){let bar=document.querySelector(".jasna-bottom-actions");if(!bar){bar=document.createElement("div");bar.className="jasna-bottom-actions";document.body.append(bar)}[pick,theme].forEach(e=>{if(e)bar.append(e)})}let h=document.querySelector(".header");if(h&&!h.querySelector(".jasna-account-link")){let a=document.createElement("a");a.className="jasna-account-link";a.href="/account";a.title="账户管理";a.setAttribute("aria-label","账户管理");a.innerHTML="<svg viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.8\" stroke-linecap=\"round\" stroke-linejoin=\"round\"><circle cx=\"12\" cy=\"8\" r=\"4\"></circle><path d=\"M4.5 20a7.5 7.5 0 0 1 15 0\"></path></svg>";h.append(a)}};new MutationObserver(mount).observe(document.body,{subtree:true,childList:true});mount()})</script>',{html:true})}}).transform(response);
 }
 return response;
}
export async function onRequest(ctx){let out;try{out=await route(ctx)}catch(e){console.error('[account-function-error]',e?.name||'Error');out=json('账户服务暂不可用，请检查 D1 配置',503)}const res=new Response(out.body,out);res.headers.set('Cache-Control','private, no-store');res.headers.set('X-Content-Type-Options','nosniff');res.headers.set('X-Frame-Options','DENY');res.headers.set('X-Frame-Options','DENY');res.headers.set('Referrer-Policy','same-origin');return res;}

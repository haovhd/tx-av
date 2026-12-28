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
  if(r.method==='GET'){const rows=(await sql('SELECT kind,item_key,display_name,added_at FROM favorites WHERE user_id=? ORDER BY added_at',me.id).all()).results;return json('',200,{items:rows})}
  if(r.method==='PUT'){
   if(!r.headers.get('Content-Type')?.startsWith('application/json'))return json('请求格式错误',400);
   const b=await r.json().catch(()=>null);if(!b||!Array.isArray(b.items)||b.items.length>12000)return json('收藏数据无效',400);
   const seen=new Set(),items=[];
   for(const v of b.items){if(!v||!['movie','actor'].includes(v.kind)||typeof v.key!=='string'||v.key.length<1||v.key.length>160||/[\\x00-\\x1f\\x7f]/.test(v.key)||typeof v.name!=='string'||v.name.length>200)return json('收藏项目无效',400);const key=v.key.trim(),name=v.name.trim();if(!key||!name)return json('收藏项目不能为空',400);const unique=v.kind+':'+key;if(seen.has(unique))continue;seen.add(unique);items.push({kind:v.kind,key,name})}
   await sql('DELETE FROM favorites WHERE user_id=?',me.id).run();for(let i=0;i<items.length;i+=80){const chunk=items.slice(i,i+80);await db.batch(chunk.map(v=>sql('INSERT INTO favorites(user_id,kind,item_key,display_name,added_at) VALUES(?,?,?,?,?)',me.id,v.kind,v.key,v.name,now)))}return json('',200,{count:items.length})
  }return json('方法不允许',405)
 }
 if(p==='/api/favorites'){
  if(!me)return json('请登录',401);
  if(r.method==='GET'){
   const rows=(await sql('SELECT kind,item_key,display_name,added_at FROM favorites WHERE user_id=? ORDER BY added_at',me.id).all()).results;
   return json('',200,{items:rows});
  }
  if(post||r.method==='PUT'){
   if(!r.headers.get('Content-Type')?.startsWith('application/json'))return json('请求格式错误',400);
   const b=await r.json().catch(()=>null);
   if(!b||!Array.isArray(b.items)||b.items.length>12000)return json('收藏数据无效',400);
   const seen=new Set(),items=[];
   for(const v of b.items){
    if(!v||!['movie','actor'].includes(v.kind)||typeof v.key!=='string'||v.key.length<1||v.key.length>160||/[\x00-\x1f\x7f]/.test(v.key)||typeof v.name!=='string'||v.name.length>200)return json('收藏项目无效',400);
    const key=v.key.trim(),name=v.name.trim();if(!key||!name)return json('收藏项目不能为空',400);
    const unique=v.kind+':'+key;if(seen.has(unique))continue;seen.add(unique);items.push({kind:v.kind,key,name});
   }
   await sql('DELETE FROM favorites WHERE user_id=?',me.id).run();
   for(let i=0;i<items.length;i+=80){const chunk=items.slice(i,i+80);await db.batch(chunk.map(v=>sql('INSERT INTO favorites(user_id,kind,item_key,display_name,added_at) VALUES(?,?,?,?,?)',me.id,v.kind,v.key,v.name,now)));}
   return json('',200,{count:items.length});
  }
  return json('方法不允许',405);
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
 if(!me)return r.method==='GET'&&(p==='/'||r.headers.get('Sec-Fetch-Mode')==='navigate')?Response.redirect(u.origin+'/account',302):json('请登录',401);
 if(!me.admin&&p.startsWith('/api/')&&!['/api/status','/api/comments','/api/comments/like','/api/feedback','/api/submissions','/api/img','/api/img.js'].includes(p))return json('需要管理员权限',403);
 if(!me.admin&&['/api/feedback','/api/submissions'].includes(p)&&!post)return json('需要管理员权限',403);
 const response=await next();
 if(response.headers.get('Content-Type')?.includes('text/html')&&p!=='/account'){
  return new HTMLRewriter().on('head',{element(e){e.append(`<script>addEventListener('DOMContentLoaded',()=>{const mount=()=>{let t=document.querySelector('.jasna-tools');if(!t)return;let a=document.createElement('a');a.href='/account';a.textContent='账户管理';t.prepend(a);observer.disconnect()};const observer=new MutationObserver(mount);observer.observe(document.body,{subtree:true,childList:true});mount()})</script><style>`+'.jasna-tools a{color:var(--blue);margin-right:auto}'+(me.admin?'':'#xd-upd{display:none!important}')+'</style>',{html:true})}}).transform(response);
 }
 return response;
}
export async function onRequest(ctx){
 let out;try{out=await route(ctx)}catch{out=json('账户服务暂不可用，请检查 D1 配置',503)}
 const res=new Response(out.body,out);res.headers.set('Cache-Control','private, no-store');res.headers.set('X-Content-Type-Options','nosniff');res.headers.set('X-Frame-Options','DENY');res.headers.set('Referrer-Policy','same-origin');return res;
}

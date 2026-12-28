export function page(me,ready){
 const role=me?(me.admin?'admin':'user'):ready?'login':'setup';
 const form=(a,title,fields)=>`<form data-action="${a}"><h2>${title}</h2>${fields}<button>${title}</button></form>`;
 const name='<label>用户名<input required name="name" autocomplete="username" maxlength="32"></label>';
 const pass='<label>密码（至少 12 位）<input name="password" required type="password" minlength="12" maxlength="128" autocomplete="new-password"></label>';
 const date='<label>到期日（北京时间，留空永久有效）<input name="date" type="date"></label>';
 return new Response(`<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Jasna-LTX · 账户</title>
<style>*{box-sizing:border-box}html{color-scheme:dark;--base:#10131b;--panel:#1c2130;--line:#48546b;--ink:#edf2fc}html.light{color-scheme:light;--base:#f3f6fb;--panel:white;--line:#ccd6e7;--ink:#182439}body{margin:6vh auto;padding:0 16px;max-width:${role==='admin'?900:480}px;background:var(--base);color:var(--ink);font:15px/1.6 system-ui}header,.row{display:flex;align-items:center;gap:10px;flex-wrap:wrap}b{margin-right:auto;font-size:19px}form,section{background:var(--panel);border:1px solid var(--line);border-radius:18px;padding:22px;margin:16px 0}h2{font-size:18px;margin:0 0 16px}input,button,a{font:inherit;color:inherit;border-radius:10px;border:1px solid var(--line);padding:9px 12px;background:var(--base)}input:not([type=checkbox]){display:block;width:100%;margin:5px 0 14px}button,a{cursor:pointer;text-decoration:none}form button{display:block;margin-top:16px;width:100%;background:#285acf;color:white}.row{padding:14px 0;border-top:1px solid var(--line)}.row input[type=date]{width:165px;margin:0}#msg:not(:empty){position:sticky;top:8px;background:#254a9e;color:white;border-radius:10px;padding:12px;z-index:1}dialog{background:var(--panel);color:inherit;border-radius:18px;border:1px solid var(--line)}dialog::backdrop{background:#0009}</style>
<header><b>Jasna-LTX</b><button id="theme">切换明暗</button>${me?'<a href="/">返回影视库</a><button id="logout">退出登录</button>':''}</header><p role="status" id="msg"></p>
${role==='setup'?form('setup','初始化管理员','<label>初始化密钥<input required type="password" name="key" autocomplete="off"></label>'+name+pass):''}
${role==='login'?form('login','登录',name+pass.replace('new-password','current-password')+'<label><input type="checkbox" name="remember" checked> 保持登录 30 天</label>'):''}
${!me&&new URLSearchParams(location.search).has('expired')?'<p>登录状态已失效，请重新登录后再加载作品。</p>':''}
${!me&&new URLSearchParams(location.search).has('expired')?'<p>登录状态已失效，请重新登录后再加载作品。</p>':''}
${me?`<p>当前账户：${me.name} · ${me.admin?'管理员':'普通用户'}</p>`:''}
${role==='admin'?form('create','创建用户',name+pass+date)+'<section><h2>用户管理</h2><div id="users"></div></section><dialog>'+form('reset','重置密码',pass)+'<button id="cancel">取消</button></dialog>':''}
${me?form('password','修改我的密码','<label>当前密码<input type="password" required name="old" autocomplete="current-password"></label>'+pass):''}
<script>
const $=s=>document.querySelector(s), msg=s=>$('#msg').textContent=s;
try{document.documentElement.classList.toggle('light',localStorage.getItem('jasna.theme')==='light')}catch{}
$('#theme').onclick=()=>{const on=document.documentElement.classList.toggle('light');try{localStorage.setItem('jasna.theme',on?'light':'dark')}catch{}};
async function api(action,data={}){const r=await fetch('/account/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...data,action})});const j=await r.json();if(!j.ok)throw Error(j.error);return j}
let target;
async function list(){const {users}=await api('list');const box=$('#users');box.replaceChildren();if(!users.length)box.textContent='尚未创建用户';
for(const u of users){const row=document.createElement('div');row.className='row';const d=document.createElement('input');d.type='date';d.title='到期日，留空为永久';if(u.expires)d.value=new Date(u.expires-1).toISOString().slice(0,10);
row.append(u.name+' · '+(u.disabled?'已禁用':!u.expires?'永久有效':u.expires<=Date.now()?'已到期':'有效至'),d);
for(const [text,a] of [['保存到期日','expiry'],u.disabled?['启用','enable']:['禁用','disable'],['重置密码','reset'],['删除','delete']]){const btn=document.createElement('button');btn.textContent=text;btn.onclick=async()=>{if(a==='reset'){target=u.id;$('dialog h2').textContent='重置密码：'+u.name;$('dialog').showModal();return}if(!confirm('确认对 '+u.name+' 执行「'+text+'」？'))return;try{await api(a,{id:u.id,date:d.value});await list();msg('已更新')}catch(e){msg(e.message)}};row.append(btn)}box.append(row)}}
if($('#users')){list().catch(e=>msg(e.message));$('#cancel').onclick=()=>$('dialog').close()}
if($('#logout'))$('#logout').onclick=async()=>{try{await api('logout');location.replace('/account')}catch(e){msg(e.message)}};
for(const f of document.forms)f.onsubmit=async e=>{e.preventDefault();const a=f.dataset.action;const btn=f.querySelector('button');btn.disabled=true;try{await api(a,{...Object.fromEntries(new FormData(f)),id:target});if(a==='login')return location.replace('/');if(a==='setup'||a==='password')return location.replace('/account');f.reset();if(a==='reset')$('dialog').close();await list();msg('操作成功')}catch(e){if(a==='reset')$('dialog h2').textContent=e.message;else msg(e.message)}finally{btn.disabled=false}};
</script></html>`,{headers:{'Content-Type':'text/html; charset=utf-8'}})
}

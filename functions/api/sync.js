// Only signed-in GitHub users with workflow permissions may dispatch sync.
const workflow = 'https://github.com/haovhd/tx-av/actions/workflows/sync.yml';
export function onRequestGet() {
  return Response.json({ok:true, workflow, manual:true});
}
export function onRequestPost() {
  return Response.json({ok:false, workflow, error:'请登录 GitHub Actions 手动运行同步'},
    {status:405,headers:{Allow:'GET'}});
}

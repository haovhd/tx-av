# tx-av

源版本 haovhd/jasna-ltx-site @ d7dacaca6dc28515c6e467860993bde4a4a4867a。目录来源与许可见 data/CATALOGUE-NOTICE.txt。

上传 GitHub 时使用仓库根目录，包含 .github/workflows。main 上每 30 分钟增量同步，每天北京时间 10:17 同步镜像。公开仓库中的 data/movies.json 不受网站登录控制。

部署前请在目标 Cloudflare 账号创建 KV 和 D1（ltx-users），在 wrangler.toml 替换两个 REPLACE_WITH 占位值，保留 LTX_KV 和 AUTH_DB 绑定。新 D1 控制台执行 schema.sql。在 Pages 生产环境配置 AUTH_SETUP 机密（随机 32 位以上），不要提交到仓库。项目名 tx-av，输出目录 .，无构建命令。首次部署后访问 /account 初始化管理员。不会复制旧站账号、登录状态或 KV 内容。

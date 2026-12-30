# 前端首次部署

先按[总流程](app-deploy.md)确认部署对象和权限。每个前端模块单独记录以下结果。

## 1. 核对构建与发布产物

- [ ] 只读检查 package.json、工作区配置、锁文件、.nvmrc 和 engines。确认模块、Node 版本、包管理器、构建命令、环境及产物目录。构建由发布方执行。
- [ ] 核对环境文件、构建配置、Router 和请求封装。记录 base 或 publicPath、路由基路径、History 或 Hash 模式、API 前缀和按需 WebSocket 地址。
- [ ] 只有产物时检查 index.html 引用、运行时配置和实际请求。无法确认的构建参数由发布方补充。源码与实际产物冲突时暂停并核对版本。
- [ ] 验证 `/data/content/<应用>/dist` 链接指向本次产物根目录，确认 Nginx 运行用户可遍历路径、读取 index.html 及其引用的资源。

## 2. 应用服务 Nginx 映射

使用 alias 指向固定入口。以子应用 `/admin/` 为例，逐行确认后按[总流程第 3 节](app-deploy.md)配置两层 Nginx。

| 请求 | 应用层预期行为 |
| --- | --- |
| `/admin` | 确认补齐尾斜杠的跳转结果及查询参数 |
| `/admin/` | `alias /data/content/example-web/dist/;` 下的 index.html |
| `/admin/assets/main.js` | 读取 dist/assets/main.js，缺失返回 404 |
| `/admin/orders/1` | History 路由在找不到实体文件时回退到 /admin/index.html |
| `/admin/#/orders/1` | Hash 片段由浏览器处理，服务器收到 /admin/ |
| `/admin-api/orders` | 匹配后端代理规则，按约定转发 |

确认入口层保留子路径。把静态资源、接口和页面导航分别匹配，限制页面回退范围。核对同域其他模块与根路径的优先级，检查入口 HTML 及带版本资源的缓存策略。

## 3. 浏览器验收

按[总流程第 4 节](app-deploy.md)分层验证。最终在实际用户网络使用正式域名，记录浏览器网络面板和控制台的脱敏结果。

- [ ] 首页显示预期模块，JS、CSS、图片和按需加载资源的路径、状态及内容类型正确。不存在的静态资源返回 404，返回 HTML 的脚本请求判为失败。
- [ ] 从首页进入子页面，复制地址到新窗口并刷新，页面仍正确显示。
- [ ] 触发约定的只读 API，核对地址、请求前缀、身份传递、跨域行为及响应内容。按需验证 WebSocket。
- [ ] 抽查同域原有应用和相邻路径，记录受影响的模块及复测结果。

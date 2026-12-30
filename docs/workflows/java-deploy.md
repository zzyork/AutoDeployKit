# Java 后端首次部署

先按[总流程](app-deploy.md)确认部署对象和权限。每个 Jar 单独记录以下结果。

## 1. 分析产物，先选 Profile

- [ ] 从源码的 Maven 或 Gradle 配置、Jar 的清单及类版本核对模块、启动类、Spring Boot 版本、编译与运行 JDK、打包命令和产物原名。源码与发布包有差异时列出差异，重新确认版本。
- [ ] 读取资源目录或 Jar 内 `BOOT-INF/classes/` 等位置的 application、bootstrap 配置，包括 properties、YAML 和多文档条件。列出识别到的 Profile、默认激活项、include、group、激活条件和来源。由用户选择本次 Profile 或有序组合。
- [ ] 用户选择后，结合基础配置、环境文件、外部导入、配置中心、环境变量、JVM 属性和命令行参数，展示预计生效值及覆盖来源。外部值缺失时保留变量名，标记待核实。

按实际发现的连接逐行填写下表，请用户逐项确认。隐藏口令、令牌和连接串内的凭据。提醒跨环境指向、localhost、默认库和多数据源差异。连接目标尚未确认时暂停启动。

| 依赖 | 脱敏地址与端口 | 库、实例或命名空间 | 来源 | 用户确认 |
| --- | --- | --- | --- | --- |
| 数据源（逐个） | 待填 | 库名、账号标识 | 待填 | 待确认 |
| Redis | 待填 | DB 编号 | 待填 | 待确认 |
| MQ / 其他 | 待填 | vhost、租户等 | 待填 | 待确认 |

## 2. 前台测试

- [ ] 确认端口、监听地址、Context Path、Controller 路径、健康接口的实际管理端口、方法及预期响应。
- [ ] 确认是否需要 attaches 挂载和 SkyWalking。需要时记录负责人及准备状态，接入另行处理。
- [ ] 核对 JDK、可用内存、端口占用、Jar 软链、运行用户、工作目录和日志权限。默认 `nginx`、`-Xms2g -Xmx2g`，允许调整。确认启动触发的迁移、定时任务、消息消费和服务注册影响。
- [ ] Agent 展示完整命令和环境差异。用户在 SSH 终端以正式运行身份进入固定目录，前台执行下例对应的实际命令。JDK、应用名、端口和 Profile 均按本次确认值替换。

```bash
/usr/local/jdk21/bin/java -Xms2g -Xmx2g -Dserver.port=8085 -Dspring.profiles.active=prod -jar /data/content/example-api/service.jar
```

- [ ] 用户反馈脱敏启动日志。Agent 独立核对 PID、实际 Profile、端口、依赖连接证据及本机健康响应。核实相对路径 `target` 与应用日志的实际落盘位置。启动失败记录首个异常，修正后重测。
- [ ] 用户在原终端按 Ctrl+C 结束测试。Agent 确认测试 PID 退出、端口释放、产物版本一致，再进入正式托管。仍在运行则等待用户处理。

## 3. Supervisor 正式托管

1. 只读检查 supervisord、supervisorctl、服务状态和 `/etc/supervisord.conf` 的 include。对照同环境、同 JDK 的 ini，复查目标目录、日志目录及端口。目标 ini 已存在时停止新建并询问用户。
2. 使用[现有模板](../../config/supervisor/program.ini)，文件名与 program 名一致。command 复用测试命令，directory 使用 `/data/content/<应用>/`，用户和环境与测试一致。展示完整 ini、目标路径、写入和指定应用更新命令及影响，等待确认。
3. 按总流程写入后回读，核对内容再执行已确认的 `supervisorctl update <应用>`。检查 `supervisorctl status <应用>`，经过 startsecs 后复核 RUNNING、端口及健康响应。BACKOFF 或 FATAL 时只读检查日志并报告。

默认 autostart=true、startsecs=10、autorestart=unexpected、redirect_stderr=true。控制台日志写入 `/data/logs/<应用>.log`，1024MB 轮转、7 个备份。按文件数量保留，天数取决于日志量。记录更新结果、运行状态和日志路径。

## 4. 接口转发与验收

核对 Context Path、实际路由和两层重写规则。以入口透传 `/order-api/items` 为例，应用层匹配普通前缀 `/order-api/` 时可选以下映射。

| 用户确认的策略 | proxy_pass 目标 | 后端收到 |
| --- | --- | --- |
| 保留 | `http://backend` | `/order-api/items` |
| 去除 | `http://backend/` | `/items` |
| 替换 | `http://backend/order/` | `/order/items` |

返回[总流程第 3、4 节](app-deploy.md)。逐层核对实际请求和预期业务响应。管理端口上的健康检查在内网验证，对外使用授权的只读业务接口。

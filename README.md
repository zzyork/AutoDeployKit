# AutoDeployKit

一个 CLI 自动化运维与部署工具，支持多台 Linux 服务器初始化、软件部署、监控安装、巡检报告及云服务管理。

面向 CentOS 7/8/9、Rocky Linux、openEuler 等基于 RPM 的发行版；具体软件的支持范围以安装提示为准。

## 功能概览

### 1. 服务器初始化 `server_ops`

- 设置主机名
- 管理软件包
- 配置 firewalld / SELinux
- 内核参数调优
- 磁盘分区与挂载
- 检查物理/虚拟磁盘的块设备、文件系统空间及 SMART 健康信息
- 系统优化
- OpenSSL 管理

磁盘状态检查在 `server_ops` 菜单选择“检查物理/虚拟磁盘状态”；目标机需具备 `lsblk`、`df`。VirtIO 虚拟磁盘会提前提示并跳过 SMART；若全部为此类设备，不再提示安装工具。其他设备先查询 SMART 支持情况，明确不支持或无法识别、打开设备时提示并跳过健康检查，不据此判定磁盘故障。缺少 `smartctl` 时，会展示通过 DNF（优先）或 YUM 安装 `smartmontools` 的命令，经确认后尝试安装并继续检查；默认取消，安装失败或无支持的包管理器时跳过 SMART，保留其他检查结果。虚拟磁盘或 RAID 控制器可能无法提供 SMART 信息，安装工具不代表设备支持透传，此时需通过宿主机或控制器工具检查物理磁盘。

通过 AI 执行服务器初始化时，按[服务器初始化流程](docs/workflows/server-init.md)调用项目内部功能，进行现状检查、变更确认和验收。流程要求保留现有软件源直接升级，覆盖系统版本检查、工具安装、安全配置、内核参数以及可选的数据盘、时钟和 Vim 配置。内部功能缺失或与执行规则冲突时暂停对应项并报告，不临时改用手工命令；各项当前限制见流程说明。CLI 仍为交互菜单，不会自动执行整套流程。

### 2. 中间件管理 `middleware_ops`

当前菜单中已接入：

- Nginx 管理
- MySQL 管理
- Redis 管理
- RabbitMQ 安装（RabbitMQ `4.2.0` / Erlang `27.3.4.11`，仅支持 `x86_64`）
- Elasticsearch 7 单节点管理：安装指定完整正式版本、安装 ES 7 最新稳定版、环境检查、服务与集群健康查看、启动和日志查看

RabbitMQ 的升级、备份和回滚尚未接入 CLI。

RabbitMQ 安装支持以下 `x86_64` 系统：

| 发行版 | 版本 | Erlang RPM 系列 |
| --- | --- | --- |
| CentOS / CentOS Stream、RHEL、Oracle Linux | 7、8、9 | 对应 el7、el8、el9 |
| Rocky Linux、AlmaLinux | 8、9 | 对应 el8、el9 |
| Anolis OS、OpenCloudOS | 7、8 | 对应 el7、el8 |
| Alibaba Cloud Linux | 2、3 | 分别为 el7、el8 |
| openEuler | `VERSION_ID=22.03` | el8 |
| HCE | `VERSION_ID=2.0` | el8 |

Anolis OS、Alibaba Cloud Linux 和 OpenCloudOS 按官方用户态兼容说明接入，尚未逐个版本进行真实服务器安装验证。目标软件源需能提供安装依赖，完整服务配置需要运行中的 systemd。Anolis OS 23、Alibaba Cloud Linux 4、OpenCloudOS 9、EL 10、Debian/Ubuntu 及 ARM 暂未适配；不会仅凭 `ID_LIKE` 放行衍生版。

当前固定安装的 RabbitMQ 4.2 系列社区支持已于 2026-07-31 结束；EL7 使用官方一次性 Erlang RPM，部署前请评估版本维护状态。

Elasticsearch 使用方式：执行 `python cli.py middleware_ops <主机组或主机>`，选择 `5. Elasticsearch管理`，再选择“安装指定版本”或“安装 ES 7 最新稳定版”。指定版本需填写完整 `7.x.y` 正式版本号；最新版从 Elastic 官方 7.17 发布记录查询，查询失败时可返回选择指定版本，不会静默使用旧版本。ES 7 属于历史系列，最高正式版本不代表仍在维护。

Elasticsearch 安装面向 Linux `x86_64`、运行中的 systemd 和具备 root/sudo 权限的环境；目标机需已有安装提示检查的命令（包括 wget、curl、tar、sha512sum、ip、ss、runuser），本机需能通过 HTTPS 读取官方发布记录及摘要文件，目标机需能访问官方安装包下载站。使用 tar.gz 自带 JDK，不自动安装依赖或修改全局 Java 环境；所选版本与系统兼容性需按 Elastic 支持范围核对，尚未进行真实服务器安装验证。

安装交互支持修改安装、数据、日志目录，集群与节点名称，HTTP 端口、JVM 堆内存、访问范围及启动选项。默认 HTTP 仅本机访问，传输端口固定 `9300` 且仅绑定回环地址；选择内网 IP 或所有 IPv4 网卡时，需要明确确认已限制访问来源。当前不配置认证或 TLS，不自动开放防火墙、关闭 SELinux 或 Swap。写入前展示配置并可返回编辑，启动与开机自启另行确认。

Elasticsearch 新装拒绝已有服务、已有目标目录及符号链接路径，数据与日志目录须为新路径，三类目录不能相互包含。路径仅支持英文、数字、下划线、点、横线和斜线。下载后校验官方 SHA-512；不足时将 `vm.max_map_count` 调至 `262144`，保持更高现有值。GC、崩溃日志与堆转储放在日志目录。失败时保留现场，不自动删除、停止、覆盖已有安装或回滚；状态、启动及应用日志读取面向本功能创建的实例，其他实例可查看 journal 日志。多主机部署会逐台创建独立单节点，不会组成集群。

### 3. 软件管理 `software_ops`

- Docker 管理
- Minio 管理
- Supervisor 管理
- JDK 管理

### 4. 监控管理 `monitor_ops`

- Prometheus 安装
- mysqld_exporter 安装
- node_exporter 安装
- redis_exporter 安装

### 5. 服务器巡检 `server_check`

- 采集系统基础信息
- 采集资源使用情况
- 检查安全配置
- 检查服务与进程状态
- 检查网络与监听端口
- 汇总近期错误日志
- 输出 Markdown 巡检报告

## CLI 安装

- Python 3.9+
- 可通过 SSH 访问目标主机
- 目标主机具备 root 或 sudo 权限
- 目标系统建议为 RHEL 系发行版

以上 SSH、权限及目标系统要求适用于服务器模块；云服务管理通过本机 HTTPS API 访问云厂商，无需 `hosts` 或 SSH。

安装项目与依赖：

```bash
pip install -e .
```

使用云服务管理时，安装官方 DNS SDK 可选依赖：

```bash
pip install -e ".[cloud]"
```

## 云服务管理 `cloud_ops`

```bash
python cli.py cloud_ops
# 安装后也可使用：autodeploykit cloud_ops
```

在“云服务管理 → 公网 DNS 解析记录管理”中选择腾讯云 DNSPod、华为云 DNS 或阿里云 DNS，再选择账号下已托管的公网域名。支持查询域名与解析记录、新增记录、修改记录值与 TTL，以及删除记录；腾讯云和阿里云的 MX 优先级也可修改。新增支持 A、AAAA、CNAME、MX、TXT、CAA、SRV 和子域 NS，实际类型、线路、TTL 下限及配额以厂商和套餐限制为准。

仅为所选厂商设置以下环境变量；程序不读取 `.env`，不保存凭据。临时凭据需同时设置对应安全令牌。

| 厂商 | 必填环境变量 | 可选环境变量 |
| --- | --- | --- |
| 腾讯云 DNSPod | `TENCENTCLOUD_SECRET_ID`、`TENCENTCLOUD_SECRET_KEY` | `TENCENTCLOUD_TOKEN` |
| 阿里云 DNS | `ALIBABA_CLOUD_ACCESS_KEY_ID`、`ALIBABA_CLOUD_ACCESS_KEY_SECRET` | `ALIBABA_CLOUD_SECURITY_TOKEN` |
| 华为云 DNS | `HUAWEICLOUD_SDK_AK`、`HUAWEICLOUD_SDK_SK` | `HUAWEICLOUD_SDK_SECURITY_TOKEN`、`HUAWEICLOUD_SDK_REGION`（默认 `cn-north-4`）、`HUAWEICLOUD_SDK_PROJECT_ID`、`HUAWEICLOUD_SDK_ENTERPRISE_PROJECT_ID`（默认 `0`） |

华为云区域项目 ID 应对应所选区域；未设置时由官方 SDK 通过 IAM 自动查询，需要相应查询权限。企业项目 ID 是另一字段：默认仅查询企业项目 `0`，其他企业项目请设置其带连字符的 UUID，菜单会显示当前查询范围；区域项目 ID 不能替代企业项目 ID。国内公网 DNS 按官方说明使用 `cn-north-4`。使用具备目标公网域名列表、记录查询和所需写操作权限的账号。仅查看时可使用只读权限，写操作会受云端权限限制。

PowerShell 配置示例（占位值需通过本机环境或密钥管理工具替换）：

```powershell
$env:TENCENTCLOUD_SECRET_ID = "<SecretId>"
$env:TENCENTCLOUD_SECRET_KEY = "<SecretKey>"
python cli.py cloud_ops
```

使用注意事项：

- 主机记录可填 `@`、`www`、`*.test`、`_sip._tcp`，或以点结尾且属于当前域名的完整名称。
- 腾讯云、阿里云每次操作一条记录。华为云每次操作整个记录集：新增或替换值时每行一个，空行结束；修改时首行留空保留全部原值，输入新值则替换全部原值。华为云删除会移除记录集的所有值。
- 腾讯云新增线路填写名称，默认“默认”；阿里云填写线路代码，默认 `default`；华为云填写线路 ID，默认 `default_view`。修改保留已有主机记录、类型、线路、状态及相关属性；改名、改类型、改线路和启停请在厂商控制台完成。
- MX：腾讯云、阿里云分别填写邮件服务器与优先级，新增默认 `10`；阿里云范围 `1–50`，腾讯云范围 `0–65535`；华为云每行填写 `10 mail.example.com.`。SRV 格式为 `优先级 权重 端口 目标域名`；CAA 例如 `0 issue "ca.example"`；华为云 TXT 输入未加引号的文本时会自动包裹引号。
- 新增、修改、删除均先展示目标和内容，再明确确认，默认取消。修改、删除会在写入前复查记录变化；云 API 不提供统一的条件写入能力，请避免同时在其他工具修改同一记录。
- 系统或锁定记录、SOA、根域 NS，以及关联别名、健康检查或腾讯云 D 监控的记录受到保护。当前不提供域名创建删除、批量变更或自动回滚。
- 解析数据仅显示在终端，不写入 `output.log`。SDK 错误脱敏后交由项目共享菜单统一报错，结束本次 DNS 操作并返回云服务菜单；缺少 SDK、输入错误和响应字段异常也采用相同的项目处理方式。不将 API 异常作为空查询结果，不为缺失的 TTL、线路或状态补值，也不在 DNS 菜单内重试或降级。写请求不会自动重试，失败或超时后请先查询现状。API 接受请求不代表公网立即生效，需考虑厂商处理和 DNS 缓存。

已通过本地离线自检及官方 SDK 请求模型验证，尚未使用真实云账号联调。

## CLI 主机清单

程序默认从当前目录读取 `hosts` 文件，格式可参考 `hosts.example`。

示例：

```ini
[webservers]
192.0.2.10 user=root port=22 password="example-password" proxy="" hostname="web-01" lan_ip="10.0.0.10" vip="" remark="示例 Web 主机"
192.0.2.11 user=admin port=22 keyfile="/path/to/private_key" proxy="" hostname="web-02" lan_ip="10.0.0.11" vip="192.0.2.100" remark="密钥认证示例"

[dbservers]
10.0.0.5 user=root port=22 keyfile="/path/to/db_key" proxy="192.0.2.2" proxy_user=jump proxy_port=22 proxy_keyfile="/path/to/jump_key" hostname="db-01" lan_ip="10.0.0.5" vip="" remark="经跳板机连接"
```

字段按以下顺序登记；解析时不限制顺序：

| 项目 | 写法 | 必填 | 说明 |
| --- | --- | --- | --- |
| 地址 | 每行首项 | 是 | 主机 IP 或域名，也是主机匹配标识 |
| 用户名 | `user` | 是 | SSH 登录用户 |
| 端口 | `port` | 是 | 1–65535 的整数，必须显式填写 |
| 密码/SSH 密钥 | `password` / `keyfile` | 至少一项 | 必须非空；同时填写时优先使用密钥 |
| 跳板机 | `proxy` | 否 | 配合 `proxy_user`、`proxy_port` 和 `proxy_password` / `proxy_keyfile` 使用 |
| 主机名 | `hostname` | 否 | 信息登记，不自动设置远程主机名 |
| 局域网 IP | `lan_ip` | 否 | 信息登记，不参与 SSH 地址选择 |
| 虚拟 IP（VIP） | `vip` | 否 | 沿用原有行为：非空时优先作为 SSH 连接地址 |
| 备注 | `remark` | 否 | 信息登记，不参与主机匹配或业务操作 |

可选字段可省略或写为 `字段=""`。选择的主机缺少必填项、端口无效或参数格式错误时，程序报错退出，不建立连接。原有配置满足必填要求即可继续使用。

含空格的值必须加引号；双引号内的双引号写成 `\"`，例如 `remark="示例 \"Web\" 主机"`。Windows 密钥路径使用双引号，例如 `keyfile="C:\Users\example\.ssh\id_ed25519"`。

## CLI 使用

```bash
python cli.py <module_name> <host_pattern>
```

`<host_pattern>` 支持：

- 主机组，例如：`webservers`
- 单个 IP，例如：`192.168.1.10`
- 多个 IP，例如：`192.168.1.10,192.168.1.11`
- 所有主机：`all`

示例：

```bash
python cli.py server_ops webservers
python cli.py middleware_ops webservers
python cli.py software_ops webservers
python cli.py monitor_ops dbservers
python cli.py server_check webservers
python cli.py cloud_ops
```

### 巡检报告

执行 `server_check` 时，程序会提示选择或输入报告目录，也可通过 `SERVER_CHECK_REPORT_DIR` 指定。

- 默认目录：`server_check/reporters`
- 输出形式：按 `组名 / 月份 / 主机报告.md` 归档

并发数量由环境变量 `MAX_WORKERS` 控制；未设置时默认最多 5 个并发。

## 许可证

本项目使用 MIT License，详见 `LICENSE`。

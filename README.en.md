# AutoDeployKit

An automation toolkit for operating multiple Linux servers over SSH. It provides interactive workflows for server initialization, software deployment, monitoring setup, and inspection report generation.

> The current repository is primarily designed for interactive CLI usage and is intended for RPM-based distributions such as CentOS 7/8/9, Rocky Linux, and OpenEuler.

---

## Currently Available Modules

The following modules can be invoked directly through `cli.py`:

- `server_ops`: server initialization
- `middleware_ops`: middleware management
- `software_ops`: software management
- `monitor_ops`: monitoring management
- `server_check`: server inspection
- `cloud_ops`：云服务管理，当前包含腾讯云 DNSPod、华为云 DNS、阿里云 DNS 的公网解析记录管理；调用时无需主机参数。

---

## Feature Overview

### 1. Server Initialization `server_ops`

- Set hostname
- Manage packages
- Configure firewalld / SELinux
- Tune kernel parameters
- Partition and mount disks
- Apply system optimization
- Manage OpenSSL

### 2. Middleware Management `middleware_ops`

Currently wired into the menu:

- Nginx management
- MySQL management
- Redis management

- RabbitMQ 安装（RabbitMQ `4.2.0` / Erlang `27.3.4.11`，仅限 `x86_64`）
- Elasticsearch 7 单节点管理：安装指定 `7.x.y` 正式版本或查询官方 ES 7 最新稳定版，检查环境、查看状态与健康、启动和查看日志。

执行 `python cli.py middleware_ops <主机组或主机>` 后选择 `5. Elasticsearch管理`。最新版从 Elastic 官方 7.17 发布记录查询，失败时可返回手动指定，不静默使用旧版本。ES 7 是历史系列，最新正式版本不代表仍在维护。仅适配 Linux x86_64 tar.gz、自带 JDK 和运行中的 systemd；需要 root/sudo、预检查列出的命令及本机/目标机相应的官方站点 HTTPS 访问能力，不自动安装依赖。所选版本与系统兼容性需另行核对，尚未进行真实服务器安装验证。

安装逐项询问目录、集群/节点名、HTTP 端口、堆内存和启动选项，预览后可以修改或取消。默认仅本机访问；内网或所有 IPv4 HTTP 监听需明确确认访问限制，不配置认证/TLS。传输接口固定回环地址及 9300 端口，不自动修改防火墙、SELinux 或 Swap。已有服务/目标目录、符号链接和相互包含的目录会阻止新装。安装校验 SHA-512，必要时将 vm.max_map_count 调至 262144，GC/崩溃日志和堆转储放入日志目录，失败保留现场。启动与开机自启另行确认；管理本功能创建的实例，多主机逐台部署独立单节点。

RabbitMQ 支持 CentOS / CentOS Stream、RHEL、Oracle Linux 7/8/9，Rocky Linux、AlmaLinux 8/9，Anolis OS、OpenCloudOS 7/8，Alibaba Cloud Linux 2/3，openEuler `22.03` 和 HCE `2.0`。Anolis OS、OpenCloudOS 按对应 el7/el8 安装，Alibaba Cloud Linux 2/3 分别按 el7/el8 安装；新增适配依据官方用户态兼容说明，尚未逐个版本进行真实服务器安装验证。软件源需提供安装依赖，完整服务配置需要运行中的 systemd。

Anolis OS 23、Alibaba Cloud Linux 4、OpenCloudOS 9、EL 10、Debian/Ubuntu 和 ARM 暂未适配。RabbitMQ 升级、备份和回滚尚未接入 CLI。固定安装的 RabbitMQ 4.2 系列社区支持已于 2026-07-31 结束。

### 3. Software Management `software_ops`

- Docker management
- Minio management
- Supervisor management
- JDK management

### 4. Monitoring Management `monitor_ops`

- Prometheus installation
- mysqld_exporter installation
- node_exporter installation
- redis_exporter installation

### 5. Server Inspection `server_check`

- Collect basic system information
- Collect resource usage
- Check security settings
- Check service and process status
- Check network and listening ports
- Summarize recent error logs
- Export Markdown inspection reports

## Project Structure

```text
.
├─ cli.py                      # Main CLI entry
├─ hosts.example               # Example hosts inventory
├─ pyproject.toml              # Python project and dependency config
├─ config/                     # Templates and config files
│  ├─ docker/
│  ├─ linux/
│  ├─ minio/
│  ├─ mysql/
│  ├─ nginx/
│  ├─ prometheus/
│  └─ supervisor/
├─ packages/                   # Local package cache
├─ cloud_ops/                  # 云服务管理
│  ├─ main.py
│  ├─ dns_manager.py
│  └─ dns_providers.py
├─ server_ops/
│  ├─ main.py
│  ├─ hostname_ops.py
│  ├─ pkg_ops.py
│  ├─ firewall_ops.py
│  ├─ kernel_optimize_ops.py
│  ├─ disk_partition_ops.py
│  ├─ system_optimize_ops.py
│  └─ openssl_upgrade.py
├─ middleware_ops/
│  ├─ main.py
│  ├─ nginx_manager.py
│  ├─ mysql_manager.py
│  ├─ redis_manager.py
│  ├─ rabbitmq_manager.py      # Installation enabled in menu
│  └─ elasticsearch_manager.py # Elasticsearch 7 single-node management
├─ software_ops/
│  ├─ main.py
│  ├─ docker_manager.py
│  ├─ jdk_manager.py
│  ├─ minio_manager.py
│  └─ supervisor_manager.py
├─ monitor_ops/
│  ├─ main.py
│  ├─ prometheus_monitor.py
│  ├─ mysql_exporter.py
│  ├─ node_exporter.py
│  └─ redis_exporter.py
├─ server_check/
│  └─ main.py
├─ scripts/
│  └─ get-pip.py
└─ utils/
   ├─ ssh_utils.py
   ├─ file_utils.py
   ├─ output.py
   ├─ menu_runner.py
   ├─ choice.py
   └─ server_utils.py
```

---

## Requirements

- Python 3.15+
- SSH access to target hosts
- root or sudo privileges on target hosts
- RHEL-family distributions are recommended

Install the project and dependencies:

```bash
pip install -e .
```

云服务管理通过本机 HTTPS API 访问云厂商，无需 `hosts`、SSH 或目标服务器权限。先安装可选依赖，再运行：

```bash
pip install -e ".[cloud]"
python cli.py cloud_ops
```

云服务启动时自动加载项目根目录的 UTF-8 `.env` 文件（每行 `变量名='密钥值'`，已有环境变量优先，不展开变量引用，修改后重启；不要提交 `.env`）：腾讯云使用 `TENCENTCLOUD_SECRET_ID` / `TENCENTCLOUD_SECRET_KEY`，阿里云使用 `ALIBABA_CLOUD_ACCESS_KEY_ID` / `ALIBABA_CLOUD_ACCESS_KEY_SECRET`，华为云使用 `HUAWEICLOUD_SDK_AK` / `HUAWEICLOUD_SDK_SK`。临时凭据对应令牌分别为 `TENCENTCLOUD_TOKEN`、`ALIBABA_CLOUD_SECURITY_TOKEN`、`HUAWEICLOUD_SDK_SECURITY_TOKEN`。华为云可设置 `HUAWEICLOUD_SDK_REGION`（默认 `cn-north-4`）及对应的 `HUAWEICLOUD_SDK_PROJECT_ID`，省略项目 ID 时 SDK 需通过 IAM 自动查询。

华为云默认查询企业项目 `0`；其他企业项目需设置 `HUAWEICLOUD_SDK_ENTERPRISE_PROJECT_ID` 为相应 UUID，菜单会显示查询范围。企业项目 ID 与区域项目 ID 不同；国内公网 DNS 按官方说明使用 `cn-north-4`。

菜单支持公网域名和记录查询、新增、修改值与 TTL、删除，以及腾讯云/阿里云 MX 优先级修改。新增支持 A、AAAA、CNAME、MX、TXT、CAA、SRV 和子域 NS。MX 优先级新增默认 `10`，阿里云范围 `1–50`、腾讯云范围 `0–65535`；腾讯云 D 监控关联记录受写保护。主机记录可填 `@`、相对名称或属于当前域名且以点结尾的完整名称；线路按厂商要求填写名称或 ID。账号需要目标域名列表、记录查询及所需写操作权限，具体限制以厂商和套餐为准。

腾讯云和阿里云按单条记录操作，华为云按整个记录集操作，多值每行一个、空行结束；修改时首行留空保留全部原值，填写新值则替换全部，删除移除整组。写入前展示完整内容并确认，默认取消；修改保留主机名、类型、线路、状态和相关属性，写前复查记录变化。系统/锁定记录、SOA、根域 NS、关联别名或健康检查的记录受到保护。当前不提供域名创建删除、批量变更、改名、改类型、改线路或启停。解析数据只在终端显示，不写入 `output.log`。SDK 错误脱敏后交由项目共享菜单统一报错并返回云服务菜单，缺少依赖、输入及响应字段异常也上交共享菜单；DNS 不另设失败恢复或降级，不把 API 异常作为空列表，不为缺失的 TTL、线路或状态补值。写请求不自动重试；失败后先查询现状，公网生效需考虑 DNS 缓存。已完成本地离线与官方 SDK 模型自检，真实云账号尚未联调。详细输入示例见 [中文使用说明](README.md#云服务管理-cloud_ops)。

---

## Skills Required for AI Agent Maintenance

When maintaining this repository with an AI Agent that supports Skills, enable at least the following Skills:

### Required Skills

- `Code`: for code changes, task planning, implementation, and verification workflows.
- `brainstorming`: for requirement clarification and design evaluation before adding features, changing behavior, or making design decisions.
- `git-essentials`: for inspecting changes, commit history, branch state, and following a safe Git workflow.

### Optional Skills

- `security-auditor`: enable when working on SSH, permissions, keys, command execution, input validation, or high-risk operations.
- `architecture-designer`: enable for module boundaries, workflow refactoring, plugin design, or batch operations architecture changes.
- `writing-plans` / `executing-plans`: enable when a clear specification exists or a larger change needs to be implemented in stages.

Agent 还应遵守 `AGENTS.md`：先读取项目指令；调用项目模块或流程前加载 `.venv`；操作远程服务器前读取 `hosts` 中的 SSH 配置，并遵守远程命令分级规则。

---

## Hosts Inventory

The program reads a `hosts` file from the current directory. See `hosts.example` for the expected format.

Example:

```ini
[webservers]
192.0.2.10 user=root port=22 password="example-password" proxy="" hostname="web-01" lan_ip="10.0.0.10" vip="" remark="Example Web host"
192.0.2.11 user=admin port=22 keyfile="/path/to/private_key" proxy="" hostname="web-02" lan_ip="10.0.0.11" vip="192.0.2.100" remark="Key authentication"

[dbservers]
10.0.0.5 user=root port=22 keyfile="/path/to/db_key" proxy="192.0.2.2" proxy_user=jump proxy_port=22 proxy_keyfile="/path/to/jump_key" hostname="db-01" lan_ip="10.0.0.5" vip="" remark="Via jump host"
```

Recommended field order (parsing is order-independent):

| Item | Field | Required | Meaning |
| --- | --- | --- | --- |
| Address | First item on the line | Yes | Host IP or domain, used for matching |
| Username | `user` | Yes | SSH login user |
| Port | `port` | Yes | Explicit integer from 1 to 65535 |
| Password / SSH key | `password` / `keyfile` | At least one | Nonempty authentication; key takes precedence when both are provided |
| Jump host | `proxy` | No | Use with `proxy_user`, `proxy_port`, and `proxy_password` / `proxy_keyfile` |
| Hostname | `hostname` | No | Inventory metadata; does not change the remote hostname |
| LAN IP | `lan_ip` | No | Inventory metadata; does not select the SSH destination |
| Virtual IP (VIP) | `vip` | No | Preserves existing behavior: used as the SSH destination when nonempty |
| Notes | `remark` | No | Inventory metadata; not used for matching or operations |

Optional fields may be omitted or set to `""`. Invalid selected entries (missing required fields, invalid ports, or malformed parameters) abort loading before any connection. Existing entries remain valid if they satisfy these requirements.

Quote values containing spaces and escape embedded double quotes as `\"`, for example `remark="Example \"Web\" host"`. Use double quotes for Windows key paths, for example `keyfile="C:\Users\example\.ssh\id_ed25519"`.

---

## Usage

### 1. General CLI

```bash
python cli.py <module_name> <host_pattern>
```

`<host_pattern>` supports:

- a host group, for example `webservers`
- a single IP, for example `192.168.1.10`
- multiple IPs, for example `192.168.1.10,192.168.1.11`
- all hosts: `all`

Examples:

```bash
python cli.py server_ops webservers
python cli.py middleware_ops webservers
python cli.py software_ops webservers
python cli.py monitor_ops dbservers
python cli.py server_check webservers
python cli.py cloud_ops
```

---

## Inspection Report Notes

When running `server_check`, the program prompts for a report output directory. You can also set `SERVER_CHECK_REPORT_DIR`.

- Default directory: `server_check/reporters`
- Output layout: `group / month / host_report.md`

Concurrency is controlled by the `MAX_WORKERS` environment variable. If unset, it defaults to at most 5 workers.

---

## Notes

- Disk partitioning, formatting, and mounting are destructive operations; verify the target disk carefully
- If target machines cannot access the internet directly, place installation packages in `packages/` for upload fallback
- During multi-host execution, failed connections are skipped and do not block other hosts
- For bastion/jump host scenarios, make sure `proxy*` parameters are configured correctly

---

## License

This project is licensed under the MIT License. See `LICENSE` for details.

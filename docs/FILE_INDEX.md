# AutoDeployKit 项目清单

> 这是源码仓库的目录、文件、模块和功能导航索引。Agent 开始任务时必须先读取本文件，再按任务需要读取 `README.md`、项目指令和具体实现。

## 使用规则

- 本文件是仓库级定位入口，不替代 `README.md` 的安装和使用说明，也不替代设计文档。
- 只收录 Git 已跟踪且计划推送的仓库文件及其所在目录，以 `git ls-files` 核验；未跟踪、被忽略、仅在本机或仓库外存在、明确不推送的路径一律不记录。新增文件纳入版本控制后再登记。
- 每次仓库变更都必须同步更新本文件；至少检查目录、文件、模块、功能、入口、关键符号和状态是否仍准确。纯文本或注释变更也要在“变更记录”中登记。
- 新增、删除、移动或重命名目录/文件，新增或移除模块、功能、入口、接口、脚本、配置或测试时，必须在同一次变更中更新对应清单项。
- Agent 的定位顺序：读取根目录 `AGENTS.md`/`CLAUDE.md` -> 读取本文件 -> 按“功能索引”定位模块和文件 -> 读取 `README.md` 确认公开用法 -> 搜索实现、入口和调用方。
- 清单只描述源码结构和公开用途，不记录真实服务器地址、账号、密码、私钥、模型密钥、报告正文或其他运行时秘密。
- 本文件的路径使用仓库相对路径；关键符号以当前源码名称记录，行号不作为稳定定位依据。

## 目录索引

| 目录 | 类型 | 用途 |
| --- | --- | --- |
| `middleware_ops/` | Python 模块 | Nginx、MySQL、Redis、RabbitMQ、Elasticsearch 中间件管理 |
| `cloud_ops/` | Python 模块 | 云服务管理；腾讯云、华为云、阿里云公网 DNS 解析记录管理 |
| `monitor_ops/` | Python 模块 | Prometheus、各类 exporter 监控安装 |
| `server_check/` | Python 模块和数据目录 | CLI 服务器巡检、配置和报告输出 |
| `server_ops/` | Python 模块 | 服务器初始化、系统配置和 OpenSSL 管理 |
| `software_ops/` | Python 模块 | Docker、Minio、Supervisor、JDK 管理 |
| `utils/` | Python 支撑模块 | SSH、文件传输、菜单、输出、发行版和软件检测 |
| `config/` | 配置模板 | Linux、Docker、MySQL、Nginx、Prometheus 等服务模板 |
| `scripts/` | 运维脚本 | 离线巡检、漏洞检查和 pip 引导 |
| `docs/` | 项目文档 | 文件索引、系统设计和专项流程 |
| `docs/workflows/` | Agent 流程文档 | 服务器初始化的前置检查、变更确认、分步执行和验收 |

## 根目录文件

| 文件 | 用途 |
| --- | --- |
| `AGENTS.md` | 源码仓库维护、Agent 操作和远程操作约束 |
| `docs/FILE_INDEX.md` | 本清单；目录、文件、功能、模块和入口的权威导航 |
| `.gitignore` | 忽略缓存、环境、凭据、运行时报告和构建产物 |
| `cli.py` | CLI 主入口；根帮助列出模块，各模块支持 `-h`/`--help`，云服务配置说明仅在云服务帮助显示，详见“入口索引” |
| `pyproject.toml` | 项目元数据、Python 3.15+ 基线、云服务可选依赖和 Python 工具配置 |
| `README.md`、`README.en.md` | 中文和英文公开使用说明 |
| `hosts.example` | CLI 九项主机字段示例；标明地址、用户、端口和认证必填，不含真实资产 |
| `LICENSE` | 木兰宽松许可证，第 2 版 |

## 入口索引

| 入口 | 调用方式 | 说明 |
| --- | --- | --- |
| `cli.py:main` | `python cli.py <module_name> <host_pattern>`；云服务为 `python cli.py cloud_ops`；安装后为 `autodeploykit` | 云服务在主机参数校验和 SSH 连接前分流；服务器模块读取主机配置、建立 SSH 连接并调用 `run(clients)` |
| `cloud_ops/main.py:run` | `cloud_ops`，无需主机参数 | 云服务菜单；当前接入公网 DNS 解析记录管理 |
| `server_ops/main.py:run` | `server_ops` | 服务器初始化菜单 |
| `middleware_ops/main.py:run` | `middleware_ops` | 中间件管理菜单 |
| `software_ops/main.py:run` | `software_ops` | 软件管理菜单 |
| `monitor_ops/main.py:run` | `monitor_ops` | 监控管理菜单 |
| `server_check/main.py:run` | `server_check` | 并发执行 CLI 巡检并写入报告 |
| `scripts/server_check_offline.sh` | Shell 直接调用 | 离线巡检辅助脚本 |
| `scripts/check_nginx_cve_2026_42945.py:main` | Python 直接调用 | Nginx CVE 检查 |
| `scripts/generate_nginx_vulnerability_report.py:main` | Python 直接调用 | 生成 Nginx 漏洞报告 |

## 功能索引

| 功能 | 首选模块/文件 | 当前状态 |
| --- | --- | --- |
| 公网 DNS 解析记录管理 | `cloud_ops/main.py`、`cloud_ops/dns_manager.py`、`cloud_ops/dns_providers.py` | CLI 已接入；通过三家官方 SDK 查询公网域名和记录，新增、修改值与 TTL/MX 优先级、删除；写入预览确认、写前复查、系统记录保护、错误脱敏；华为云按完整记录集操作，真实账号尚未联调 |
| 主机清单解析和 SSH 连接 | `cli.py`、`utils/ssh_utils.py` | CLI 已接入；校验地址、用户、端口和至少一种认证；保留 `hostname`、`lan_ip`、`remark` 登记信息；VIP 优先连接行为不变 |
| 服务器初始化专项流程 | `docs/workflows/server-init.md`、`AGENTS.md` | Agent 按任务触发读取；各项修改强制调用内部业务功能，明确菜单/函数映射与当前能力缺口，禁止手工命令兜底；覆盖版本检查、保留现有软件源直接升级、工具、安全与调优、可选磁盘/时间/Vim；不等于一键执行入口，不改变现有模块行为 |
| 主机名设置 | `server_ops/hostname_ops.py` | CLI 菜单已接入 |
| 软件包和 DNF 仓库管理 | `server_ops/pkg_ops.py` | CLI 菜单已接入 |
| firewalld/SELinux 管理 | `server_ops/firewall_ops.py` | CLI 菜单已接入；添加规则支持逗号/空格分隔的多个端口、范围和服务，整批校验去重、命令预览确认、逐条添加及单次重载确认 |
| 内核 limits/sysctl 调优 | `server_ops/kernel_optimize_ops.py` | CLI 菜单已接入 |
| 磁盘分区、LVM 和挂载 | `server_ops/disk_partition_ops.py` | CLI 菜单已接入；具有破坏性 |
| 物理/虚拟磁盘状态 | `server_ops/disk_partition_ops.py` | CLI 菜单已接入；查看块设备、空间和 SMART 状态；提前提示并跳过 VirtIO 块设备，其他设备先查询 SMART 能力；缺少 smartctl 时展示 DNF/YUM 安装命令并经确认安装 smartmontools，失败则跳过 SMART |
| NTP、vimrc、SELinux 系统优化 | `server_ops/system_optimize_ops.py` | CLI 菜单已接入 |
| OpenSSL 升级和 libssl 修复 | `server_ops/openssl_upgrade.py` | CLI 菜单已接入 |
| Nginx 安装、升级、备份、回滚 | `middleware_ops/nginx_manager.py` | CLI 菜单已接入 |
| MySQL 安装、升级、备份、回滚 | `middleware_ops/mysql_manager.py` | CLI 菜单已接入；MySQL 8.0 最新版本从 Oracle 官方发布记录查询，仅接受有已到期正式发布日期的条目，排除内部版与预发布版 |
| Redis 安装、备份、回滚 | `middleware_ops/redis_manager.py` | CLI 菜单已接入；安装密码输入以星号掩码回显 |
| RabbitMQ 安装 | `middleware_ops/rabbitmq_manager.py` | CLI 菜单已接入；支持现有 EL7/8/9、指定 openEuler/HCE 及新增 Anolis OS/OpenCloudOS 7/8、Alibaba Cloud Linux 2/3 的 x86_64 安装路径；升级、备份、回滚尚未接入菜单 |
| Elasticsearch 7 单节点管理 | `middleware_ops/elasticsearch_manager.py` | CLI 菜单已接入；指定完整正式版本或查询官方 ES 7 最新版；交互配置、SHA-512 校验、systemd、启动、健康与日志查看；仅 Linux x86_64，真实服务器安装尚未验证 |
| Prometheus 安装 | `monitor_ops/prometheus_monitor.py` | CLI 菜单已接入 |
| node-exporter 安装 | `monitor_ops/node_exporter.py` | CLI 菜单已接入 |
| mysqld-exporter 安装 | `monitor_ops/mysql_exporter.py` | CLI 菜单已接入 |
| redis-exporter 安装 | `monitor_ops/redis_exporter.py` | CLI 菜单已接入 |
| Docker 和 Compose 管理 | `software_ops/docker_manager.py` | CLI 菜单已接入；Docker 安装前校验配置模板并检查命令结果 |
| Minio 管理 | `software_ops/minio_manager.py` | CLI 菜单已接入 |
| Supervisor 管理和 ini 管理 | `software_ops/supervisor_manager.py` | CLI 菜单已接入；远程修改受根目录规则约束 |
| JDK 查询和安装 | `software_ops/jdk_manager.py` | CLI 菜单已接入 |
| CLI 服务器巡检 | `server_check/main.py` | 已接入；负责巡检及报告输出 |
| Nginx 漏洞检查和报告 | `scripts/check_nginx_cve_2026_42945.py`、`scripts/generate_nginx_vulnerability_report.py` | 独立脚本，不属于 CLI 菜单 |

## CLI 模块和文件

### `cloud_ops/`：云服务管理

| 文件 | 模块职责 | 关键符号 |
| --- | --- | --- |
| `cloud_ops/main.py` | 云服务菜单，启动时自动读取项目根目录 .env，已有环境变量优先；不依赖主机清单或 SSH，复用共享菜单及异常处理 | `operations`、`run` |
| `cloud_ops/dns_manager.py` | 厂商和公网域名选择、记录展示、常用类型输入校验、变更预览确认、写前复查及系统记录保护；提示、警告、成功输出复用共享状态函数并关闭日志，表格保留 Rich | `manage_dns`、`change_record`、`validate_record`、`full_name`、`_guard` |
| `cloud_ops/dns_providers.py` | 官方 SDK 的腾讯云 DNSPod、阿里云 DNS、华为云 DNS 适配，域名/记录分页、环境凭据及临时令牌、缺失凭据时的 .env 配置提示、华为云企业项目范围、腾讯云 D 监控状态、单次写请求和错误脱敏 | `TencentDNS`、`AlibabaDNS`、`HuaweiDNS`、`DNSProvider`、`Zone`、`Record`、`CloudError`、`required_env`、`api_error` |
| `cloud_ops/__init__.py` | 包标识 | 无公开入口 |

### `server_ops/`：服务器初始化

| 文件 | 模块职责 | 关键符号 |
| --- | --- | --- |
| `server_ops/main.py` | 注册服务器初始化菜单 | `operations`、`run` |
| `server_ops/hostname_ops.py` | 校验并设置主机名 | `is_valid_hostname`、`manage_hostname` |
| `server_ops/pkg_ops.py` | 基础依赖、软件包和 DNF 仓库操作 | `manage_packages`、`manage_dnf_repos`、`list_dnf_repos`、`add_dnf_repo`、`modify_dnf_repo_url`、`delete_dnf_repo` |
| `server_ops/firewall_ops.py` | firewalld 规则和 SELinux 操作 | `manage_firewall_selinux`、`manage_firewalld`、`list_rules`、`add_rules`、`delete_rules` |
| `server_ops/kernel_optimize_ops.py` | limits、sysctl 检查和调优 | `check_and_optimize_limits`、`check_and_optimize_sysctl`、`kernel_optimize` |
| `server_ops/disk_partition_ops.py` | 分区、LVM、挂载、磁盘占用和状态检查 | `check_disk_status`、`list_unmounted_disks`、`create_lvm_and_mount`、`manage_disk_partition` |
| `server_ops/system_optimize_ops.py` | NTP、vimrc、SELinux 优化 | `configure_ntpdate`、`optimize_vimrc`、`disable_selinux`、`manage_system_optimize` |
| `server_ops/openssl_upgrade.py` | OpenSSL 1.1/3 升级和运行库修复 | `upgrade_openssl_1_1_1`、`upgrade_openssl_v3`、`fix_libssl_so3`、`manage_ssl` |
| `server_ops/__init__.py` | 包标识 | 无公开入口 |

### `middleware_ops/`：中间件管理

| 文件 | 模块职责 | 关键符号 |
| --- | --- | --- |
| `middleware_ops/main.py` | 注册中间件菜单 | `operations`、`run` |
| `middleware_ops/nginx_manager.py` | Nginx 安装、升级、备份、回滚 | `install_nginx`、`upgrade_nginx`、`backup_nginx`、`rollback_nginx`、`list_nginx_backups`、`manage_nginx` |
| `middleware_ops/mysql_manager.py` | MySQL 安装、升级、备份、回滚；仅解析 mysqld 标识的服务端版本，兼容 PATH、常见 RPM 路径和项目默认解压目录；菜单每轮刷新检测 | `get_mysql_server_version`、`install_mysql`、`upgrade_mysql8`、`backup_mysql`、`rollback_mysql`、`list_mysql_backups`、`manage_mysql` |
| `middleware_ops/redis_manager.py` | Redis 安装、备份、回滚；安装密码输入以星号掩码回显 | `_read_redis_password`、`install_redis`、`backup_redis`、`rollback_redis`、`list_redis_backups`、`manage_redis` |
| `middleware_ops/rabbitmq_manager.py` | RabbitMQ 安装及版本相关配置 | `install_rabbitmq`、`upgrade_rabbitmq`、`backup_rabbitmq`、`rollback_rabbitmq`、`list_rabbitmq_backups`、`manage_rabbitmq` |
| `middleware_ops/elasticsearch_manager.py` | Elasticsearch 7 指定版本/最新版单节点安装，参数交互预览、环境与路径检查、官方摘要校验、JVM 诊断目录配置、旧版 JVM 兼容、systemd 和实例状态管理；远程命令逐条经过 SSH 组件 | `manage_elasticsearch`、`install_elasticsearch`、`_environment`、`_preflight`、`_render`、`_jvm_options`、`_health` |
| `middleware_ops/__init__.py` | 包标识 | 无公开入口 |

### `monitor_ops/`：监控管理

| 文件 | 模块职责 | 关键符号 |
| --- | --- | --- |
| `monitor_ops/main.py` | 注册监控菜单 | `operations`、`run` |
| `monitor_ops/prometheus_monitor.py` | Prometheus 安装和管理 | `install_prometheus`、`manage_prometheus` |
| `monitor_ops/node_exporter.py` | node-exporter 安装、端口和指标检查 | `install_node_exporter`、`manage_node_exporter` |
| `monitor_ops/mysql_exporter.py` | mysqld-exporter 安装 | `install_mysqld_exporter`、`manage_mysql_exporter` |
| `monitor_ops/redis_exporter.py` | redis-exporter 安装 | `install_redis_exporter`、`manage_redis_exporter` |
| `monitor_ops/__init__.py` | 包标识 | 无公开入口 |

### `software_ops/`：软件管理

| 文件 | 模块职责 | 关键符号 |
| --- | --- | --- |
| `software_ops/main.py` | 注册软件菜单 | `operations`、`run` |
| `software_ops/docker_manager.py` | Docker、Compose 安装、Docker 配置校验和失败检查 | `install_docker`、`install_docker_compose`、`manage_docker` |
| `software_ops/minio_manager.py` | Minio 安装和管理 | `install_minio`、`manage_minio` |
| `software_ops/supervisor_manager.py` | Supervisor 安装和 ini 增删改 | `install_supervisor`、`configure_ini`、`add_ini`、`modify_ini`、`delete_ini`、`manage_supervisor` |
| `software_ops/jdk_manager.py` | JDK 版本查询、下载和安装 | `get_current_jdk_version`、`get_foojay_jdk_package`、`install_jdk`、`manage_jdk` |
| `software_ops/__init__.py` | 包标识 | 无公开入口 |

## 巡检模块和文件

| 文件 | 模块职责 | 关键符号 |
| --- | --- | --- |
| `server_check/main.py` | 注册检查项、执行 CLI 巡检、写 Markdown 报告 | `CHECK_HANDLERS`、`inspect_server`、`choose_report_path`、`run` |
| `server_check/common.py` | 默认巡检配置和配置合并 | `DEFAULT_CONFIG`、`load_config` |
| `server_check/server_info.py` | 主机基础信息 | `server_info` |
| `server_check/server_resources.py` | CPU、内存、磁盘、Swap 资源 | `system_resources` |
| `server_check/security.py` | 安全配置检查 | `security_info` |
| `server_check/services.py` | systemd 服务状态 | `service_status` |
| `server_check/network.py` | 网络和监听端口 | `network_info` |
| `server_check/docker.py` | Docker 状态和容器信息 | `docker_status` |
| `server_check/supervisor.py` | Supervisor 状态 | `supervisor_status` |
| `server_check/error_logs.py` | journal 和日志文件错误汇总 | `log_error` |
| `server_check/monitors.py` | 监控服务状态 | `monitors` |
| `server_check/config.json` | 巡检配置覆盖项 | JSON 配置，不含凭据 |
| `server_check/__init__.py` | 包标识 | 无公开入口 |

## 共享模块和文件

| 文件 | 模块职责 | 关键符号 |
| --- | --- | --- |
| `utils/ssh_utils.py` | Paramiko 连接、跳板机、命令执行和关闭；命令入口支持显式使用登录用户原样执行，默认提权行为不变 | `ssh_connect`、`close_ssh_client`、`run_command`、`run_command_live` |
| `utils/file_utils.py` | 下载、上传、校验、远端文件比较和版本/EOL 查询；Oracle MySQL 8.0 发布记录按正式发布日期筛选公开稳定版本，无匹配时返回失败，不回退到页面最大版本号 | `download_file`、`upload_file`、`remote_download_or_upload`、`compare_file_content`、`get_stable_version`、`get_eol_date` |
| `utils/linux_distro.py` | 解析 `/etc/os-release`，按发行版和版本映射 RPM 系列；Anolis OS/OpenCloudOS 7/8 对应 EL7/8，Alibaba Cloud Linux 2/3 对应 EL7/8，不依赖 ID_LIKE 放行 | `_parse_os_release`、`get_linux_distribution` |
| `utils/software_check.py` | 检查软件是否安装、进程是否运行 | `check_software_started` |
| `utils/server_utils.py` | IP 地址校验 | `is_valid_ip` |
| `utils/menu_runner.py` | 共享菜单循环、操作分发及异常处理；支持无主机无参调用、逐主机调用和整组调用，`clients=None` 表示无主机操作 | `run_menu` |
| `utils/choice.py` | 是/否确认和菜单选择 | `confirm_yes_no`、`menu_choice` |
| `utils/output.py` | CLI 输出缓冲、日志和状态输出；信息、成功、警告、错误函数支持通过 `log_output=False` 仅输出终端，默认仍写日志 | `buffer_output`、`log`、`print_info`、`print_success`、`print_warning`、`print_error`、`print_header`、`print_step` |
| `utils/__init__.py` | 包标识 | 无公开入口 |

## 配置、部署和文档文件

| 文件或目录 | 用途 |
| --- | --- |
| `pyproject.toml` | 项目元数据、依赖、命令入口、打包、ruff 和 mypy 配置；`cloud` 可选依赖提供三家官方 DNS SDK |
| `config/docker/` | Docker daemon、service、socket 模板 |
| `config/linux/` | vimrc、sysctl 和软件源模板 |
| `config/minio/` | Minio 配置和 systemd service 模板 |
| `config/mysql/` | MySQL 配置和 systemd service 模板 |
| `config/nginx/` | Nginx 配置和 systemd service 模板 |
| `config/prometheus/` | Prometheus、node、MySQL、Redis exporter 配置和 service 模板 |
| `config/redis/` | Redis systemd service 模板 |
| `config/supervisor/` | Supervisor 配置、service 和程序 ini 模板 |
| `docs/SYSTEM_DESIGN.md` | 系统架构、防火墙批量添加、分层 CLI 帮助、Python 基线、云服务凭据与 DNS 数据流、共享输出及验证边界 |
| `docs/workflows/server-init.md` | 独立服务器初始化流程；必要项、可选项、重复执行与验收要求，说明现有模块复用边界 |
| `README.md` | 中文项目介绍、功能、环境、安装和使用说明 |
| `README.en.md` | 英文项目说明 |
| `LICENSE` | 木兰宽松许可证，第 2 版 |
| `monitor.html` | 独立监控页面资源，当前不属于 Python CLI 主入口 |

### `config/` 具体文件

| 目录 | 文件 |
| --- | --- |
| `config/docker/` | `daemon.json`（有效 JSON）、`docker.service`、`docker.socket` |
| `config/linux/` | `.vimrc`、`sysctl.conf`、`temp.repo` |
| `config/minio/` | `minio.conf`、`minio.service` |
| `config/mysql/` | `my.cnf`、`mysqld.service` |
| `config/nginx/` | `nginx.conf`、`nginx.service` |
| `config/prometheus/` | `mysqld-exporter.service`、`mysqld_exporter.conf`、`node-exporter.service`、`prometheus.service`、`prometheus.yml`、`redis-exporter.service` |
| `config/redis/` | `redis.service` |
| `config/supervisor/` | `program.ini`、`supervisord.conf`、`supervisord.service` |

## 变更记录

- 2026-12-10：收紧 Agent 远程操作约束，明确禁止生成、上传及执行远程脚本或在单次 SSH 调用中组合多条操作；澄清本地编排脚本只能逐条调用 SSH 并检查结果。

- 2026-12-10：SSH 普通及实时命令入口新增关键字参数 `elevate=False`，以登录用户原样执行命令，不依赖 profile、bash 或 su；默认提权逻辑和已有调用方式不变。

- 2026-12-08：同步系统设计文档，补充分层帮助与参数契约、Python 3.15 基线、项目根目录 .env 加载、凭据缺失指引、云 DNS 交互与适配边界，以及共享输出日志开关和附加属性隐藏；区分历史防火墙验证与本次离线云服务验证。

- 2026-12-08：DNS 列表及变更预览取消逐条显示附加属性，保留记录表格；附加属性仍供校验、写前复查与更新使用。

- 2026-12-08：共享信息、成功、警告和错误输出新增可选日志开关，默认保持原行为；DNS 管理复用统一状态提示并关闭日志，Rich 保留表格和菜单显示。完成输出兼容性、缓冲和 DNS 预览确认的离线自检。

- 2026-12-08：Python 基线升级为 3.15，云服务依赖新增 python-dotenv；启动时读取项目根目录 .env，保留环境变量优先，不展开变量引用；缺失凭据提示、CLI 帮助与公开文档同步改为文件配置方式。

- 2026-12-08：三家云厂商缺失必需凭据时，在错误中显示当前缺失变量的 .env 配置示例、文件位置、重启及详细帮助提示；示例仅使用占位符，不显示已有密钥。

- 2026-12-08：CLI 改用标准库 argparse 分层帮助：根帮助仅列模块，`cloud_ops --help` 展示云 DNS 安装、环境凭据及菜单说明，服务器模块帮助展示主机参数及示例。帮助正常退出，缺失或无效参数按 argparse 返回 2；帮助和参数校验均在业务模块导入、主机读取及连接前完成，保留现有六个模块的启动用法。

- 2026-12-04：新增独立系统设计文档，依据当前代码记录架构、防火墙批量添加及失败边界；补充文档导航，修正 README 精简后的巡检索引说明。完成模拟 SSH 自检，未执行远程操作。

- 2026-12-04：按 `AGENTS.md` 重写中文 README，精简为规定章节及千字内的功能、安装、用法和安全提示；许可证说明与现有文件一致。

- 2026-12-04：索引更名为 `FILE_INDEX.md`，同步引用；在 `AGENTS.md` 中明确索引仅描述各文件的主要功能，不写详细实现逻辑。

- 2026-12-04：防火墙添加规则支持逗号、中文逗号和空白分隔的多个端口、范围及服务；整批校验后沿用服务映射，未指定协议统一询问，去重并展示目标及完整命令，确认后逐条添加，失败提示部分成功且不自动重载，全部成功后另行确认单次重载并检查结果。共享端口校验拒绝非 ASCII 数字与超长数值。同步使用说明；仅离线自检，未执行远程修改。

- 2026-12-03：SMART 健康检查前先提示并跳过 VirtIO 块设备，全部为此类设备时不安装工具；其他设备通过 smartctl 设备信息查询识别明确不支持、类型识别或设备打开失败，提前提示并跳过健康检查，保留健康异常位的后续检查。同步公开说明，未执行远程操作。

- 2026-12-03：磁盘状态检查在遍历设备前统一检测 smartctl；缺失时通过现有 DNF/YUM 安装模式展示 smartmontools 安装命令并默认取消，经确认后尝试安装、验证命令可用再继续。检测异常、取消或安装失败时跳过 SMART，避免逐盘重复报命令不存在；同步使用说明，未执行远程安装。

- 2026-12-03：修复 MySQL 最新版本查询误选 Oracle 内部发布版（如 8.0.50）而生成 404 下载地址的问题；共享版本查询对 MySQL 8.0 发布记录仅接受有正式日期且日期不晚于当前 UTC 日期的条目，排除内部版、未发布版及预发布版，无匹配时明确失败，其他软件查询规则不变。未执行远程安装。

- 2026-12-03：服务器初始化统一使用项目内部业务功能，补充每项菜单及函数入口、只读查询边界和现有实现缺口；移除直接通过 SSH 自行完成修改的兜底，缺失或冲突项暂停并报告。同步 AGENTS 专项约束及使用说明，保留现有源、firewalld 运行与自启和远程确认要求；仅改文档，未修改业务模块或执行远程操作。

- 2026-12-03：服务器初始化调整为保留现有软件源直接升级，移除换源、源目录备份及单独缓存重建步骤；源异常时暂停并报告，额外仓库接入另作独立任务，保留升级事务预览与确认要求。同步使用说明及模块复用边界；仅变更文档，未执行远程操作。

- 2026-12-03：新增服务器初始化独立流程，接入 AGENTS 触发入口和中文使用说明；整理 yum/dnf 版本分支与更新事务预览、按需工具安装、firewalld 运行并开机自启及 SSH 放行验收、受限 SELinux 需求、业务驱动调优及可选数据盘/时间/Vim 的检查与验收，补充 ntpdate 时间跳变评估。仅变更文档，未执行远程操作或修改现有运维模块。

- 2026-12-02：明确远程修改须先展示具体配置或差异、完整命令和影响，询问并等待用户明确确认后再执行及验证；目标请求、工具权限及自动批准不代替具体命令确认，执行范围变化须重新确认。

- 2026-11-27：本地调试入口区分服务器管理与云服务管理；云服务启动仅传入 `cloud_ops`，无需选择主机，服务器模块继续使用模块与主机参数。
- 2026-11-27：云服务入口改为复用 `utils/menu_runner.py` 的项目共享菜单及异常处理，共享菜单增加无主机无参操作支持；移除 DNS 局部失败恢复、缺 SDK 后继续菜单、腾讯云 API 异常转空列表及响应缺失时补写 TTL/线路/状态的策略；SDK 仅捕获官方异常类型作脱敏转换，其余异常直接交由共享菜单处理；同步使用说明及本地自检。
- 2026-11-27：新增 `cloud_ops` 云服务模块及腾讯云 DNSPod、华为云 DNS、阿里云 DNS 公网解析记录管理，CLI 在读取主机清单和连接 SSH 前分流；支持域名/记录查询、新增、修改记录值与 TTL/MX 优先级、删除，保留厂商线路及状态，华为云按完整记录集操作；环境凭据和临时令牌、分页、变更预览确认、写前复查、系统记录保护、错误脱敏及不落日志输出；增加 `cloud` 官方 SDK 可选依赖并接入打包及工具配置，同步两份公开说明。真实云账号尚未联调。
- 2026-11-24：服务器初始化菜单新增只读磁盘状态检查，展示块设备、文件系统空间及可用的 SMART 健康信息。
- 2026-11-04：新增 Elasticsearch 7 单节点管理并注册中间件菜单；支持指定完整正式版本和官方 ES 7 最新稳定版查询、配置预览编辑及确认、独立运行用户与目录、SHA-512 校验、JVM 堆与诊断日志配置、systemd 及健康验证；默认回环访问，外部 HTTP 需明确确认网络限制，保留回环传输接口；同步中英文使用说明。完成本地自检与官方版本/摘要读取验证，真实服务器安装尚未验证。
- 2026-11-04：依据官方用户态兼容说明扩展 RabbitMQ 安装发行版名单，新增 Anolis OS/OpenCloudOS 7/8、Alibaba Cloud Linux 2/3；在 RPM 检查前识别系统并处理识别失败，确认提示展示系统与 RPM 系列；使用 ncurses-libs，并由 yum/dnf 安装已校验的本地 Erlang RPM 及其声明依赖；同步两份使用说明及验证边界。
- 2026-11-04：Redis 安装密码输入复用 Typer 终端读键能力，以星号掩码回显，支持退格并保留空密码重输校验，不新增依赖。
- 2026-11-04：MySQL 8.0 最新版本查询源由 EL9 RPM 目录改为 Oracle 官方 MySQL 8.0 发布记录页，复用现有版本解析及 `8.0.` 前缀限定，避免 RPM 目录旧响应导致版本滞后。
- 2026-11-04：收紧 MySQL 版本解析，仅接受 `mysqld Ver` 输出，拒绝相同版本格式的客户端输出；移除菜单全局版本状态，每轮重新检测并明确提示未检测到服务端。
- 2026-11-04：MySQL 菜单、安装后验证、备份和回滚校验统一读取 `mysqld --version`，避免仅安装客户端时误判服务端已安装；安装后使用用户指定目录下的服务端二进制验证，并检查命令退出状态及版本格式。
- 2026-11-02：整理九项主机字段，新增 `hostname`、`lan_ip` 并保留 `remark`；共享加载入口强制校验必填项、端口范围和参数格式，错误不回显凭据；同步示例及使用说明。
- 2026-10-27：明确所有远程操作仅允许分批次通过 SSH 组件执行单条命令，每次检查结果后再继续，禁止拼接或包装执行多条命令；移除不存在且未被 Git 跟踪的 `CLAUDE.md` 清单项。
- 2026-10-26：在 `hosts.example` 和中英文使用说明中补充可选 `remark="备注内容"` 及引号用法；复用现有解析器忽略未使用字段的行为，备注不进入主机连接配置。

# AutoDeployKit 项目清单

> 这是源码仓库的目录、文件、模块和功能导航索引。Agent 开始任务时必须先读取本文件，再按任务需要读取 `README.md`、项目指令和具体实现。

## 使用规则

- 本文件是仓库级定位入口，不替代 `README.md` 的安装和使用说明，也不替代设计文档。
- 只收录 Git 已跟踪且计划推送的仓库文件及其所在目录，以 `git ls-files` 核验；未跟踪、被忽略、仅在本机或仓库外存在、明确不推送的路径一律不记录。新增文件纳入版本控制后再登记。
- 每次仓库变更都必须同步更新本文件；至少检查目录、文件、模块、功能、入口、关键符号和状态是否仍准确。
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
| `config/` | 配置模板 | 随 Wheel 分发的 Linux、Docker、MySQL、Nginx、Prometheus 等服务模板 |
| `scripts/` | 运维脚本 | 离线巡检、漏洞检查和 pip 引导 |
| `docs/` | 项目文档 | 文件索引、系统设计和专项流程 |
| `docs/workflows/` | Agent 流程文档 | 服务器初始化、应用首次部署与上线验收 |

## 根目录文件

| 文件 | 用途 |
| --- | --- |
| `AGENTS.md` | 源码仓库维护、Agent 操作、本地与远程操作判定、SSH 隧道与配置原子替换例外、远程权限约束 |
| `docs/FILE_INDEX.md` | 本清单；目录、文件、功能、模块和入口的权威导航 |
| `.gitignore` | 忽略缓存、环境、凭据、运行时报告和构建产物 |
| `cli.py` | CLI 主入口；根帮助列出模块，主机选择保序去重并检测连接冲突，批量失败返回非零退出码，各模块支持 `-h`/`--help`，云服务配置说明仅在云服务帮助显示，详见“入口索引” |
| `pyproject.toml` | 项目元数据、Python 3.15+ 基线、云服务可选依赖、Wheel 模板与巡检配置清单、Python 工具配置 |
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
| `server_check/main.py:run` | `server_check` | 并发巡检、写入报告并汇总成功、失败和部分完成主机 |
| `scripts/get-pip.py` | Python 直接调用 | pip 安装引导脚本 |
| `scripts/server_check_offline.sh` | Shell 直接调用 | 离线巡检、默认 Docker 上下文与多文件系统检查、敏感日志过滤和独立报告发布 |
| `scripts/check_nginx_cve_2026_42945.py:main` | Python 直接调用 | Nginx CVE 检查 |
| `scripts/generate_nginx_vulnerability_report.py:main` | Python 直接调用 | 生成 Nginx 漏洞报告 |

## 功能索引

| 功能 | 首选模块/文件 | 当前状态 |
| --- | --- | --- |
| 公网 DNS 解析记录管理 | `cloud_ops/main.py`、`cloud_ops/dns_manager.py`、`cloud_ops/dns_providers.py` | CLI 已接入；通过三家官方 SDK 查询公网域名和记录，新增、修改值与 TTL/MX 优先级、删除；写入预览确认、写前复查、系统记录保护、错误脱敏；华为云按完整记录集操作，真实账号尚未联调 |
| 主机清单解析和 SSH 连接 | `cli.py`、`utils/ssh_utils.py` | 按组或地址匹配去重，目标缺失或连接配置冲突时整批中止。校验代理、地址、用户、端口和认证方式，保留登记信息，优先连接 VIP。 |
| 服务器初始化专项流程 | `docs/workflows/server-init.md`、`AGENTS.md` | Agent 按任务触发读取；各项修改强制调用内部业务功能，明确菜单/函数映射与当前能力缺口，禁止手工命令兜底；覆盖版本检查、保留现有软件源直接升级、工具、安全与调优、可选磁盘/时间/Vim；不等于一键执行入口，不改变现有模块行为 |
| 主机名设置 | `server_ops/hostname_ops.py` | CLI 菜单已接入 |
| 软件包和 DNF 仓库管理 | `server_ops/pkg_ops.py` | CLI 菜单已接入 |
| firewalld 启用与规则管理 | `server_ops/firewall_ops.py` | CLI 菜单已接入；添加规则支持逗号/空格分隔的多个端口、范围和服务，整批校验去重、命令预览确认、逐条添加及单次重载确认 |
| 内核 limits/sysctl 调优 | `server_ops/kernel_optimize_ops.py` | CLI 菜单已接入 |
| 磁盘分区、LVM 和挂载 | `server_ops/disk_partition_ops.py` | CLI 菜单已接入，初始化会清空磁盘，需人工确认 |
| 物理/虚拟磁盘状态 | `server_ops/disk_partition_ops.py` | CLI 菜单已接入；查看块设备、空间和 SMART 状态；提前提示并跳过 VirtIO 块设备，其他设备先查询 SMART 能力；缺少 smartctl 时展示 DNF/YUM 安装命令并经确认安装 smartmontools，失败则跳过 SMART |
| NTP、vimrc、SELinux 系统优化 | `server_ops/system_optimize_ops.py` | CLI 菜单已接入 |
| OpenSSL 升级和 libssl 修复 | `server_ops/openssl_upgrade.py` | CLI 菜单已接入 |
| Nginx 安装、升级、备份、回滚 | `middleware_ops/nginx_manager.py` | CLI 菜单已接入 |
| MySQL 安装、程序和配置备份与离线恢复 | `middleware_ops/mysql_manager.py` | CLI 菜单已接入，数据库数据需独立备份。升级菜单项尚未实现 |
| Redis 安装、备份、回滚 | `middleware_ops/redis_manager.py` | CLI 菜单已接入，支持程序、配置和服务文件备份，自动回滚要求安装布局一致 |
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
| `cloud_ops/dns_manager.py` | 厂商和公网域名选择、记录展示、序号与记录字段逐项校验及原位重试、变更预览确认、写前复查及系统记录保护；提示、警告、成功输出复用共享状态函数并关闭日志，表格保留 Rich | `manage_dns`、`change_record`、`validate_record`、`full_name`、`_guard` |
| `cloud_ops/dns_providers.py` | 官方 SDK 的腾讯云 DNSPod、阿里云 DNS、华为云 DNS 适配，域名/记录分页、环境凭据及临时令牌、缺失凭据时的 .env 配置提示、华为云企业项目范围、腾讯云 D 监控状态、单次写请求和错误脱敏 | `TencentDNS`、`AlibabaDNS`、`HuaweiDNS`、`DNSProvider`、`Zone`、`Record`、`CloudError`、`required_env`、`api_error` |
| `cloud_ops/__init__.py` | 包标识 | 无公开入口 |

### `server_ops/`：服务器初始化

| 文件 | 模块职责 | 关键符号 |
| --- | --- | --- |
| `server_ops/main.py` | 注册服务器初始化菜单 | `operations`、`run` |
| `server_ops/hostname_ops.py` | 确认主机名变更并校验 hosts 写入 | `is_valid_hostname`、`manage_hostname` |
| `server_ops/pkg_ops.py` | 基础包逐项验证、DNF 事务预览复核、软件源冲突检测与写后回读，拒绝删除 | `confirmed_transaction`、`manage_packages`、`manage_dnf_repos`、`list_dnf_repos`、`add_dnf_repo`、`modify_dnf_repo_url`、`delete_dnf_repo` |
| `server_ops/firewall_ops.py` | firewalld 状态、启动、规则添加和重载校验，拒绝删除 | `manage_firewall_selinux`、`manage_firewalld`、`list_rules`、`add_rules`、`delete_rules` |
| `server_ops/kernel_optimize_ops.py` | limits 追加和回读、sysctl 差异检查、创建与受控替换 | `check_and_optimize_limits`、`check_and_optimize_sysctl`、`kernel_optimize` |
| `server_ops/disk_partition_ops.py` | 分区、LVM、挂载点安全预检、磁盘占用和状态检查 | `check_disk_status`、`list_unmounted_disks`、`create_lvm_and_mount`、`manage_disk_partition` |
| `server_ops/system_optimize_ops.py` | chrony 配置变更核对与同步验证、定时任务复查与独占新建、vimrc 配置和 SELinux 只读检查 | `configure_ntpdate`、`optimize_vimrc`、`disable_selinux`、`manage_system_optimize` |
| `server_ops/openssl_upgrade.py` | 通过 RPM/DNF 核对多架构运行库并升级 OpenSSL 1.1.1/3，重装发行版运行库 | `upgrade_openssl_1_1_1`、`upgrade_openssl_v3`、`fix_libssl_so3`、`manage_ssl` |
| `server_ops/__init__.py` | 包标识 | 无公开入口 |

### `middleware_ops/`：中间件管理

| 文件 | 模块职责 | 关键符号 |
| --- | --- | --- |
| `middleware_ops/main.py` | 注册中间件菜单 | `operations`、`run` |
| `middleware_ops/nginx_manager.py` | Nginx 版本检测、配置冲突预检、语法与服务验证、安装、备份前置的升级、配置迁移与服务文件回滚校验 | `install_nginx`、`upgrade_nginx`、`backup_nginx`、`rollback_nginx`、`list_nginx_backups`、`manage_nginx` |
| `middleware_ops/mysql_manager.py` | MySQL 服务端版本检测、专用目录安装、初始化与配置复核、服务与端口验证、程序和配置备份与分项离线恢复 | `get_mysql_server_version`、`install_mysql`、`backup_mysql`、`rollback_mysql`、`list_mysql_backups`、`manage_mysql` |
| `middleware_ops/redis_manager.py` | Redis 发行摘要校验、安装、双端版本和监听进程检测、备份、回滚；密码掩码输入与受限配置传输 | `_read_redis_password`、`install_redis`、`backup_redis`、`rollback_redis`、`list_redis_backups`、`manage_redis` |
| `middleware_ops/rabbitmq_manager.py` | RabbitMQ 与 Erlang 固定摘要校验、安装、版本、服务与端口连通性检测、程序和服务配置备份回滚 | `install_rabbitmq`、`upgrade_rabbitmq`、`backup_rabbitmq`、`rollback_rabbitmq`、`list_rabbitmq_backups`、`manage_rabbitmq` |
| `middleware_ops/elasticsearch_manager.py` | Elasticsearch 7 指定版本/最新版单节点安装，参数交互预览、环境与路径检查、官方摘要校验、JVM 诊断目录配置、旧版 JVM 兼容、服务文件回读、自启和实例状态管理；远程命令逐条经过 SSH 组件 | `manage_elasticsearch`、`install_elasticsearch`、`_environment`、`_preflight`、`_render`、`_jvm_options`、`_health` |
| `middleware_ops/__init__.py` | 包标识 | 无公开入口 |

### `monitor_ops/`：监控管理

| 文件 | 模块职责 | 关键符号 |
| --- | --- | --- |
| `monitor_ops/main.py` | 注册监控菜单 | `operations`、`run` |
| `monitor_ops/prometheus_monitor.py` | Prometheus 发行清单校验、安装、配置语法、自启与端口验证 | `install_prometheus`、`manage_prometheus` |
| `monitor_ops/node_exporter.py` | node-exporter 安装与发行校验、已有安装的独立服务配置、自启、端口归属和指标检查 | `install_node_exporter`、`manage_node_exporter` |
| `monitor_ops/mysql_exporter.py` | mysqld-exporter 发行清单校验、安装、版本、自启及端口归属验证及凭据配置 | `install_mysqld_exporter`、`manage_mysql_exporter` |
| `monitor_ops/redis_exporter.py` | redis-exporter 发行清单校验、安装、密码文件属主与权限核验、版本、自启与端口归属复查 | `install_redis_exporter`、`manage_redis_exporter` |
| `monitor_ops/__init__.py` | 监控安装架构预检、Exporter 发行包路径、解压与版本校验、启动端口复查 | `require_amd64`、`exporter_package`、`unpack_exporter`、`check_start_port` |

### `software_ops/`：软件管理

| 文件 | 模块职责 | 关键符号 |
| --- | --- | --- |
| `software_ops/main.py` | 注册软件菜单 | `operations`、`run` |
| `software_ops/docker_manager.py` | Docker 和 Compose 共用安装菜单、版本检测、Compose 摘要校验、Docker 配置和客户端及服务端版本验证 | `install_docker`、`install_docker_compose`、`manage_docker` |
| `software_ops/minio_manager.py` | MinIO 镜像摘要校验、安装、服务双端口和防火墙验证 | `install_minio`、`manage_minio` |
| `software_ops/supervisor_manager.py` | Supervisor 安装、自启与监听验证、本地 Web UI 认证、子应用配置新建、替换与回读，目录与端口复查、指定应用更新和运行验证，拒绝删除 | `install_supervisor`、`configure_ini`、`add_ini`、`modify_ini`、`delete_ini`、`manage_supervisor` |
| `software_ops/jdk_manager.py` | JDK 路径和版本检测、Foojay 包详情校验、下载与安装版本复核 | `get_current_jdk_version`、`get_foojay_jdk_package`、`install_jdk`、`manage_jdk` |
| `software_ops/__init__.py` | 包标识 | 无公开入口 |

## 巡检模块和文件

| 文件 | 模块职责 | 关键符号 |
| --- | --- | --- |
| `server_check/main.py` | 执行 CLI 巡检、汇总主机结果与风险、并发发布独立报告并限制 POSIX 文件权限 | `CHECK_HANDLERS`、`inspect_server`、`choose_report_path`、`run` |
| `server_check/common.py` | 内置及外部巡检配置加载、缺失回退、值校验和检查状态判定 | `DEFAULT_CONFIG`、`load_config`、`valid_service_state` |
| `server_check/server_info.py` | 主机基础信息 | `server_info` |
| `server_check/server_resources.py` | CPU、内存、多文件系统磁盘使用率、Swap 与进程名及资源占用排行 | `system_resources` |
| `server_check/security.py` | 安全配置检查 | `security_info` |
| `server_check/services.py` | systemd 服务状态及候选名称校验 | `service_status` |
| `server_check/network.py` | 网络和监听端口 | `network_info` |
| `server_check/docker.py` | Docker 默认上下文的容器状态与资源使用情况 | `docker_status` |
| `server_check/supervisor.py` | Supervisor 状态 | `supervisor_status` |
| `server_check/error_logs.py` | journal 和日志文件错误汇总、敏感片段过滤 | `log_error` |
| `server_check/monitors.py` | 监控服务状态 | `monitors` |
| `server_check/config.json` | 巡检配置覆盖项及服务候选顺序 | JSON 配置，不含凭据 |
| `server_check/__init__.py` | 包标识 | 无公开入口 |

## 共享模块和文件

| 文件 | 模块职责 | 关键符号 |
| --- | --- | --- |
| `utils/ssh_utils.py` | SSH 主机信任、连接目标标识、直连与跳板机认证、连接超时、Paramiko 通道执行、命令预览和结果检查，支持标准输入及分流读取 | `ssh_connect`、`close_ssh_client`、`run_command`、`run_command_live`、`change_preview`、`check_result` |
| `utils/file_utils.py` | 内置模板定位、发行摘要、缓存与压缩包校验、下载及取消状态返回、流式上传、目标预检、摘要校验、分步确认独占新建与同目录配置原子替换、忽略空行的配置差异比较和正式版本/EOL 查询；Oracle MySQL 8.0 发布记录按正式发布日期筛选公开稳定版本，无匹配时返回失败，不回退到页面最大版本号 | `CONFIG_DIR`、`download_file`、`download_and_upload`、`check_upload_target`、`prepare_config`、`upload_file`、`upload_text`、`format_systemd_env_value`、`upload_file_with_vars`、`remote_download_or_upload`、`compare_file_content`、`get_stable_version`、`get_eol_date` |
| `utils/linux_distro.py` | 解析 `/etc/os-release`，按发行版和版本映射 RPM 系列；Anolis OS/OpenCloudOS 7/8 对应 EL7/8，Alibaba Cloud Linux 2/3 对应 EL7/8，不依赖 ID_LIKE 放行 | `_parse_os_release`、`get_linux_distribution` |
| `utils/software_check.py` | 安装版本、systemd 加载与自启状态、进程及端口归属检查 | `check_software_started`、`verify_unit`、`verify_enabled`、`verify_started`、`verify_version` |
| `utils/server_utils.py` | IP 地址与 TCP 端口校验、监听与进程查询命令 | `is_valid_ip`、`tcp_port`、`listen_query` |
| `utils/menu_runner.py` | 共享菜单循环、操作分发、终端异常提示，按显式失败返回值和异常汇总批量结果；支持无主机无参调用、逐主机调用和整组调用，`clients=None` 表示无主机操作 | `run_menu` |
| `utils/choice.py` | 支持中断取消的确认和菜单选择 | `confirm_yes_no`、`menu_choice` |
| `utils/output.py` | CLI 输出缓冲、复合敏感字段和多行日志过滤、状态输出；信息、成功、警告、错误函数支持通过 `log_output=False` 仅输出终端，默认仍写日志 | `buffer_output`、`log`、`print_info`、`print_success`、`print_warning`、`print_error`、`print_header`、`print_step` |
| `utils/__init__.py` | 包标识 | 无公开入口 |

## 配置、部署和文档文件

| 文件或目录 | 用途 |
| --- | --- |
| `pyproject.toml` | 项目元数据、依赖、命令入口、打包、ruff 和 mypy 配置；`cloud` 可选依赖提供三家官方 DNS SDK |
| `config/docker/` | Docker daemon、service、socket 模板 |
| `config/linux/` | vimrc、sysctl 和软件源模板 |
| `config/minio/` | Minio 配置和 systemd service 模板 |
| `config/mysql/` | MySQL 配置和限制数据、日志目录权限的 systemd 模板 |
| `config/nginx/` | Nginx 配置和 systemd service 模板 |
| `config/prometheus/` | Prometheus、node、MySQL、Redis exporter 配置和 service 模板 |
| `config/redis/` | Redis systemd service 模板 |
| `config/supervisor/` | Supervisor 本机监听配置、service 和程序 ini 模板 |
| `docs/SYSTEM_DESIGN.md` | 系统架构、CLI 批量结果、防火墙、云 DNS、共享输出、资源打包、巡检与监控、磁盘初始化、Redis 和 MySQL 文件备份与恢复、SSH 与配置写入、版本选择和下载、Nginx 升级、Exporter 安装、应用首次上线及验收范围 |
| `docs/workflows/server-init.md` | 独立服务器初始化流程；必要项、可选项、重复执行与验收要求，说明现有模块复用边界 |
| `docs/workflows/app-deploy.md` | 应用首次上线总流程、分层验收和分阶段实施方案 |
| `docs/workflows/java-deploy.md` | Java 配置确认、前台测试、Supervisor 托管及接口转发 |
| `docs/workflows/frontend-deploy.md` | 前端构建信息、静态资源映射和浏览器验收 |
| `README.md` | 中文项目介绍、功能、环境、安装和使用说明 |
| `README.en.md` | 英文项目说明 |
| `LICENSE` | 木兰宽松许可证，第 2 版 |
| `monitor.html` | 独立监控页面，串行轮询接口并展示超时和检测结果 |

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

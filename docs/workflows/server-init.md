# 服务器初始化流程

## 1. 适用范围与执行约定

本流程用于 RPM 系 Linux 服务器的新机初始化、初始化检查和缺项补齐。每次执行必要项的现状检查；修改仅针对本次确认的缺项。可选项须由用户选定。初始化各项统一调用本项目内部功能，执行入口见第 6 节。

- 项目定位、本地虚拟环境、主机配置读取、SSH 通道及远程命令权限遵守根目录 [AGENTS.md](../../AGENTS.md)。本文不是远程修改授权。
- 先核对第 6 节的功能入口及实际实现，再调用对应业务函数或 CLI 菜单；业务模块内部通过 `utils/ssh_utils.py` 执行远程命令。每次只执行一条远程命令，检查结果后再继续；禁止合并多步远程操作。
- 已有业务功能必须复用；缺失能力或与本文、根目录规则冲突的分支标为“内部功能待补齐”或“受规则限制”，暂停该项。不得复制模块命令、临时编写脚本、替换 SSH 执行函数或直接调用 SSH 工具完成同一修改。
- 只读预检和验收优先使用内部查询功能；没有专用查询入口的检查，允许通过项目 `utils/ssh_utils.py` 逐条读取。会刷新缓存等有写入副作用的查询不属于此例外，仍须有符合约束的内部入口及用户确认。
- 先展示目标、准确差异或完整新配置、每条完整命令、影响与验证方法，再取得用户明确确认。已确认的一组命令无需逐条重复询问；范围改变须重新确认。
- 下文命令和配置块仅用于核对内部实现、展示变更及验收，不是独立执行入口，也不授予补写另一套实现的权限。展示模块实际将执行的命令；与示例不一致时先判定是否满足本文要求，不能以示例替代实际行为。占位值须核实、校验并进行 shell 引用；非 root 场景须展示模块实际提权后的完整命令。
- 修改配置前先读取原内容，展示合并后的配置，使用唯一备份路径并核实备份成功；不覆盖旧备份。重复运行须先比较目标状态，避免重复追加、重复建卷或重复注册任务。
- 失败时暂停依赖该结果的后续操作，保留现场；不自动删除、停止、回滚或通过重启解决。超时或 SSH 断开后先检查真实状态，再判断是否重试。
- 真实主机信息、凭据和运行结果不写入 Git 仓库。本文仅保留通用流程和占位符。

## 2. 输入与范围

执行前确定：

| 输入 | 要求 |
| --- | --- |
| 目标服务器 | 本地 `hosts` 中唯一匹配的条目；多台服务器逐台核对与汇报 |
| 目标 hostname | 用户提供或明确确认的目标值；不能仅因 hosts 已登记便自动设置 |
| 软件源 | 保留现有软件源配置，直接使用当前已启用仓库升级；初始化不更换或新增软件源 |
| 更新范围 | 全量更新或约定范围；已有业务需明确维护窗口、备份与快照条件 |
| 工具集 | 必要基础工具，以及用户选定的诊断、编译、开发工具 |
| 安全与调优目标 | firewalld 必须运行并开机自启；明确管理/业务放行规则、SELinux 目标及业务所需内核参数 |
| 可选项 | 改密、数据盘、时钟同步、Vim；数据盘需额外确认唯一设备与挂载点 |

未确定的项目标记为待确认；可先检查其现状，不猜测目标。

## 3. 只读预检

在任何修改前，分别检查：

```bash
cat /etc/os-release
uname -r
uname -m
id
hostnamectl status
cat /etc/hostname
uptime
free -h
df -hT
lsblk -o NAME,PATH,SIZE,TYPE,FSTYPE,UUID,MOUNTPOINT
findmnt
ip address show
ip route show
ss -lntup
timedatectl status
```

按实际存在的命令补充检查：包管理器及现有仓库配置、包管理事务占用、firewalld 状态与规则、SELinux 状态、时间服务和现有定时任务。包管理查询可能刷新元数据、写缓存或日志，不能仅凭“查询”当作只读；此类动作移至确认后的软件更新步骤。缺少命令应标记“未检查”，不能当作状态正常。读取权限不足先说明所需权限。

完成标准：已确认系统、架构、权限、磁盘空间、现有服务及本次变更范围。预检失败或存在未完成包管理事务时，不开始依赖该条件的修改。

## 4. 必要项

### 4.1 主机名

内部入口：`server_ops.hostname_ops.manage_hostname`。仅将已确认的目标输入该功能；附带的 hosts 写入需另行核对和确认。

1. 比较当前主机名与已确认的目标。目标须符合 hostname 规则，并避免与同环境已有主机重名；校验标签、长度和非法字符，不接受 shell 表达式。
2. 检查云初始化、配置管理工具是否会在启动时重设 hostname。若存在，先明确由谁维护，不擅自修改其配置。
3. 当前值已一致则跳过；否则确认后执行：

```bash
hostnamectl set-hostname <目标主机名>
```

4. `/etc/hosts` 只在确有本地解析需求时单独提出准确差异，保留回环与已有记录；不将真实主机地址加入仓库。

验收：`hostnamectl --static`、`hostname` 和 `/etc/hostname` 与目标一致；有解析需求时检查 `getent hosts <目标主机名>`。主机名设置不等于 DNS 登记完成。

### 4.2 保留现有软件源

内部查询入口：`server_ops.pkg_ops.list_dnf_repos`。其调用链 `list_repo_files` 当前含 `test … && echo … || true` 复合查询，不符合单条命令规则，修正前暂停该入口；必要的只读补查按第 1 节经项目 SSH 组件逐条读取。不进入仓库新增、修改、删除菜单；无软件源变更步骤。

先识别发行版，再确定包管理器。CentOS 7 常用 yum；EL8/EL9 系通常用 dnf；衍生发行版以本机和发行版文档为准。不能仅因存在 dnf 就将系统视为 CentOS。

- 初始化不更换软件源，不下载或覆盖 repo 文件，不新增、删除、启用或禁用仓库；保留已有 GPG 和 TLS 校验。
- 读取现有仓库配置，确认与系统版本、架构匹配后直接进入 4.3 软件更新。不单独安排源目录备份、缓存清理或 `makecache`；由更新查询/事务按需刷新元数据。
- 当前源不可达、元数据/签名校验失败或版本不匹配时，暂停依赖该源的升级和安装，报告具体原因；源修复作为初始化之外的独立任务处理。
- CentOS Linux 7 已结束常规维护；使用现有源升级不代表恢复持续安全支持，不在初始化中跨大版本升级。

验收：升级使用当前已启用仓库，未执行软件源配置变更；源异常未被忽略或通过关闭校验绕过。

### 4.3 软件更新

内部入口：`server_ops.pkg_ops.upgrade_packages`。当前实现固定执行 `dnf makecache && dnf update -y`，未提供下述事务预览及 yum 分支，且合并命令不符合逐条执行要求。因此当前升级项标为“内部功能待补齐”，不得绕过函数直接执行下文命令。

1. 展示包管理查询可能产生的缓存/日志写入并取得确认后，查询待更新内容：dnf 系用 `dnf check-update`，yum 系用 `yum check-update`。此命令退出码 100 表示存在更新，0 表示无更新，其他错误须检查。
2. `check-update` 不等于实际事务预览。取得缓存写入等动作的确认后，用与拟执行范围一致的 `dnf update --assumeno` 或 `yum update --assumeno` 解析事务；该命令因主动拒绝可能非零退出，应核对事务输出，不能将其当作更新成功。展示全部安装、升级、替换和移除动作，特别检查 installonly_limit 引起的旧内核清理。关注内核、OpenSSH、systemd、glibc 及业务软件的包维护脚本和服务动作；若包含禁止的删除、停止操作，或无法核实副作用，则暂停事务并说明。执行前仓库或包状态有变化时重新预览、确认。
3. 用户确认后，按已选分支执行一条更新命令：

```bash
dnf update -y
```

或：

```bash
yum update -y
```

4. 升级直接使用现有已启用仓库；不更换软件源或跨大版本升级，不自动移除冲突包或降级来强行完成。事务若要修改仓库配置或安装新增仓库的发行包，暂停并报告，避免间接改变软件源。

验收：事务成功且目标软件版本可查；再次查询待更新项，区分失败、排除、版本锁定和仓库变化。更新内核后记录当前运行内核与已安装内核的差异；需要重启时记为待办，当前规则下不执行重启。不能把“软件已更新”写成“新内核已运行”。

### 4.4 工具与依赖安装

内部入口：`server_ops.pkg_ops.install_base_deps`、`install_base_tools`。当前按固定清单预览并复核 DNF 事务，完成后逐项查询 RPM 提供者；只在实际清单及全部副作用符合本次确认范围时调用。需要自选清单、yum 或其他未实现分支时标为“内部功能待补齐”，不自行拼接安装命令。

下面按用途整理原始清单。每次先检查已安装版本和仓库中可用包名，再生成实际安装列表；包名不匹配时查证发行版对应名称，不让一个缺失包阻断整组而不说明。

| 分组 | 候选软件包 | 选择规则 |
| --- | --- | --- |
| 基础工具 | unzip zip vim git net-tools lrzsz bind-utils dos2unix tree rsync openssh-clients wget curl bc tar lsof | 默认检查；按本次批准的清单安装，wget 去重 |
| 观测与诊断 | sysstat irqbalance nmap iptraf iotop htop iftop net-snmp telnet | 按需安装；iptraf 可能对应 iptraf-ng，iotop 可能有替代包；安装软件不代表自动开启服务或 SNMP 监听 |
| 存储 | lvm2 xfsprogs | 选择 LVM/XFS 数据盘方案时安装 |
| 构建与开发 | gcc gcc-c++ make glibc-headers python3 sqlite-devel | 有编译或开发需求时安装，不作为所有服务器的默认开发环境 |
| 时间同步 | chrony；旧环境可选 ntpdate 和 cronie | 按 5.3 选择单一方案 |

示例：实际包名和范围确认后，dnf 分支的基础工具安装可为：

```bash
dnf install -y unzip zip vim git net-tools lrzsz bind-utils dos2unix tree rsync openssh-clients wget curl bc tar lsof
```

yum 系使用对应 yum 命令。仅使用现有已启用仓库，不因缺包自动接入额外仓库（例如 EPEL）；缺失项单列，额外仓库接入另作独立任务。

htop、iftop 优先使用已配置可信仓库中的包。原始清单的 htop 2.2.0、iftop 0.17 和 HTTP 下载地址不作为固定安装方案。内部安装功能未覆盖的软件标为缺失；源码安装另作独立功能任务，不在初始化中临时下载、编译或安装。遇到已有目录或命令路径时先检查，不以强制软链接覆盖已有程序。

验收：用 `rpm -q <实际包名>` 和对应命令验证每个目标软件。缺失项必须单列；安装命令成功或 `--skip-broken` 返回成功不能代替逐包验收。

### 4.5 防火墙与 SELinux

内部入口：`server_ops.firewall_ops.manage_firewall_selinux` 下的 `manage_firewalld`、`list_rules`、`add_rules`。关闭/禁用分支不得选择；当前 `manage_firewalld` 仅在 inactive 启动分支中询问自启，active 但未 enabled 时无法补齐，须报告“内部功能待补齐”。离线准备规则、指定 zone 或 SELinux 策略等需求若无对应内部功能，同样暂停，不直接执行替代命令。

firewalld 是必要项，目标为**运行中（active）且开机自启（enabled）**；已同时满足则保留并验证规则，缺项在展示具体动作并取得确认后补齐。根目录 AGENTS.md 当前禁止停止、关闭类操作，因此不执行停止/禁用 firewalld、`setenforce 0` 或将 SELinux 配置改为 disabled，也不通过现有菜单绕过限制。SELinux 先检查现状，关闭需求按当前规则标为受限。

分别检查（命令存在时）：

```bash
systemctl is-active firewalld
systemctl is-enabled firewalld
firewall-cmd --get-active-zones
firewall-cmd --list-all-zones
getenforce
sestatus
cat /etc/selinux/config
```

非零状态需结合含义判断：服务 inactive 不等于查询失败。firewalld 未运行时不能仅凭命令失败判定无过滤规则，按实际栈补查 nftables/iptables 和外部安全组。

启用步骤：

1. 检查 firewalld 是否安装、systemd 是否可用、单元是否 masked；缺包时先单独展示安装命令并确认，masked 时先查明原因，不能直接绕过。发现其他防火墙管理器或与 Docker/现有 nftables、iptables 的规则冲突时，先评估，不自动停止其他服务。
2. **启动前先保障管理通道**：核实实际 SSH 端口、管理来源网段、接口归属和将生效的 zone，以及业务必需端口。不能假设 SSH 使用 22 或默认 zone。服务未启动时，使用本机支持的离线配置工具检查、备份并按确认后的差异准备永久规则；无法安全准备放行规则则暂停启动。服务已运行时同时检查运行时与永久规则，不能仅修改其中一份便认为完成。
3. 展示规则的匹配范围、放行动作、运行时/永久差异及启用命令，取得用户明确确认。根据缺失状态分别执行以下单条命令，每步检查结果：

```bash
systemctl start firewalld
systemctl enable firewalld
```

4. firewalld 已运行时不重复启动；已 enabled 时不重复设置。需要 reload 应单独展示和确认。保留现有 SSH 会话，并通过项目 SSH 组件新建连接验证管理入口，不能仅凭原会话仍存活判断可达。
5. SELinux 按业务处理标签、布尔值或策略，每项修改仍需确认；不默认关闭。

验收：`systemctl is-active firewalld` 返回 `active`，`systemctl is-enabled firewalld` 返回 `enabled`；实际 zone 与接口/来源匹配，管理和业务放行在运行时与永久配置中均正确，并验证新 SSH 连接及所需业务连通性。缺包、服务启动失败、启动条件受阻或未能验证时，firewalld 项不得标为完成。开机自启通过配置核验，未重启实测须如实说明；SELinux 状态和受限需求单列。

### 4.6 内核参数与资源限制

内部入口：`server_ops.kernel_optimize_ops.kernel_optimize` 下的 `check_and_optimize_limits`、`check_and_optimize_sysctl`。当前分别追加固定 65535 限制、覆盖 sysctl 模板，且模板备份失败后仍继续上传；不满足下述差异合并和备份要求时不得批准写入。独立配置文件方案尚未在这些功能中实现，标为“内部功能待补齐”。

必要动作是检查和评估；没有业务指标或明确目标时保留现状，不套用通用“大数值”模板。

1. 读取目标参数的运行值、`/etc/sysctl.conf`、`/etc/sysctl.d/` 及发行版配置目录中相关条目，确定最终覆盖关系；同时检查 limits、PAM、systemd 服务限制。
2. 按业务说明每个参数的理由、当前值、目标值、资源影响与生效范围。系统转发、反向路径检查、TCP 行为必须结合网络拓扑；保留设备、真实时钟与硬件相关调校。
3. 仓库 `config/linux/sysctl.conf` 仅供逐项审阅：当前含重复的 `tcp_keepalive_time`、`tcp_syncookies = 0`、`ip_forward = 1` 和固定大内存值，不直接整文件覆盖系统。
4. 对已确认参数生成独立配置文件，例如 `/etc/sysctl.d/90-autodeploykit.conf`；先检查该文件是否存在和同名参数是否在更晚加载文件中被覆盖。展示完整内容后写入，再单独应用：

```bash
sysctl -p /etc/sysctl.d/90-autodeploykit.conf
```

5. 文件句柄等限制需区分内核上限、PAM 登录会话和服务 `LimitNOFILE`；不降低已有更高且有效的业务限制。若需服务重启，作为单独变更展示并确认，不自动重启。

验收：每个目标参数的运行值正确，持久配置覆盖关系明确；limits 在对应新会话/实际进程中验证。只写配置但未生效的项单列。

## 5. 可选项

### 5.1 修改密码

仅在用户明确选定账号后处理。先检查账号存在、登录认证方式及当前连接是否依赖该密码。密码不出现在命令参数、仓库、日志或最终报告中。

当前 `server_ops` 菜单没有修改密码入口，标为“内部功能待补齐”；不在初始化流程中直接执行 `passwd`、拼接明文密码或另开终端代办。

验收：通过受控方式验证新认证可用，保留原连接直到验证完成；报告仅记录结果。

### 5.2 新磁盘分区、LVM 与挂载

内部入口：`server_ops.disk_partition_ops.manage_disk_partition` → `create_lvm_and_mount`，只读检查使用 `check_disk_status`、`list_unmounted_disks`。现有创建路径固定为 GPT → LVM（`vg_data/lv_data`，用尽 VG 空间）→ XFS → 挂载，不提供普通分区直接挂载分支。挂载点在格式化后才询问，且缺少下述 fstab 备份、挂载点冲突等完整保护；调用前无法满足全部条件时标为“内部功能待补齐”，不得改用手工分区命令。

这是破坏性操作，单独确认，不包含在笼统的“初始化”授权中。仅面向经用户确认的全新空闲数据盘；已有分区、签名、数据、LVM/RAID 归属或使用状态不明时停止该项。

只读检查包括：

```bash
lsblk -o NAME,PATH,SIZE,TYPE,FSTYPE,UUID,MOUNTPOINT
findmnt
pvs
vgs
lvs
cat /etc/fstab
```

另对候选设备执行 `wipefs -n <设备路径>`、`blkid <设备路径>` 和 `fdisk -l <设备路径>`，并检查其所有子设备、swap、RAID、device-mapper 等占用；仅“未挂载”不足以认定空盘。检查无权限或工具不足时不继续。

用户需确认：设备唯一标识（如可用的 by-id）、容量、分区表方案、分区范围、VG/LV 名称、文件系统、挂载点、是否用满容量及未来扩容需求。不能默认设备为 `/dev/sdb`，也不能把 NVMe 分区拼成 `/dev/nvme0n11`。

- 新数据盘优先评估 GPT；原始 `fdisk` 的 `t → 8e` 属于 MBR 类型用法，不用于 GPT 流程。按实际工具展示准确非交互分区命令或经确认的交互方案。
- 分区命令批准并执行后，重新检查设备和新分区路径；系统未识别新分区时暂停，不继续建卷。
- 确认分区为空、VG/LV 名称均未占用，再逐条执行已确认的命令。以下是步骤模板，容量参数由用户确认：

```bash
pvcreate <新分区路径>
vgcreate <VG名称> <新分区路径>
lvcreate -L <容量> -n <LV名称> <VG名称>
mkfs.xfs /dev/<VG名称>/<LV名称>
```

- 只有明确选择用尽该 VG 当前剩余空间时，才将 lvcreate 容量参数改为 `-l 100%FREE`。不使用强制格式化参数。
- 挂载点已存在时先检查其内容、挂载状态、路径类型；非空、符号链接或已被其他挂载占用时停止该项，不覆盖业务目录。新目录创建须包含在变更清单中。
- 读取新文件系统 UUID，备份 `/etc/fstab`，检查 UUID、设备和挂载点重复/冲突，展示合并后准确内容，再写入一条记录：

```fstab
UUID=<新文件系统UUID> <挂载点> xfs defaults 0 0
```

- 说明磁盘缺失时的启动影响，`nofail` 仅在业务接受缺盘继续启动时选用。先用 `findmnt --verify --verbose` 检查；再仅挂载本次目标，避免 `mount -a` 触发无关条目。若系统提示 systemd 缓存需重载，单独展示并确认 `systemctl daemon-reload`。

```bash
mount <挂载点>
```

验收：`pvs`、`vgs`、`lvs`、`lsblk -f`、`findmnt <挂载点>`、`df -hT <挂载点>` 一致；UUID 和 fstab 唯一且验证通过。配置检查不能替代重启测试，当前规则下将“启动挂载未实测”如实记录。任何失败均保留现场，不删除分区、PV/VG/LV 或重新格式化重试。

### 5.3 时钟与时区

内部入口：`server_ops.system_optimize_ops.configure_ntpdate`。当前固定 `ntp.aliyun.com`，优先保留运行中的同步服务，ntpdate 使用 -B 并配置每日 3 点任务，chrony 分支检查同步状态和时间源；尚未支持自定义时间源或控制已有 chrony 配置中的步进策略。与已确认目标或时间安全要求不符时标为“内部功能待补齐”；时区设置也无独立菜单入口，不直接执行替代命令。

先检查 `timedatectl status`、现有 chronyd/ntpd/systemd-timesyncd 服务、配置及 root 定时任务；区分时区显示和 UTC 校时。系统时间偏差影响 HTTPS 时先提出校时方案，不通过跳过 TLS 验证处理。

- 优先保留已健康运行的同步服务；新方案优先 chrony。仅在已有服务不冲突且获得确认后安装、配置并启动。已有另一同步服务时，当前规则下不擅自停止，先报告冲突。
- 保留云平台或内网批准的时间源。公网时间源如 `ntp1.aliyun.com` 仅作为候选，实际地址和出口策略需核实。
- 对 chrony，先读取并合并配置；示意配置为 `server <已确认NTP服务器> iburst`。已有服务需要 reload/restart 时另行展示完整动作并确认，不假设配置自动生效。
- 用 `chronyc tracking`、`chronyc sources -v`、`systemctl is-active chronyd` 验证来源、偏差和同步状态；服务 active 本身不代表已同步。
- `chronyc makestep` 会使时间跳变，不作为默认初始化步骤。对运行中业务先评估数据库、证书、日志和定时任务影响。
- 仅旧环境明确选择 ntpdate 且没有其他同步服务时，才配置其任务。ntpdate 默认可能向前或向后跳变时间，需同样评估业务影响；展示命令时明确是否允许步进。不允许跳变时核实当前实现支持 `-B` 并采用渐进调整，偏差过大或无法保证该行为时暂停。先确认真实可执行路径、crond 状态和现有 crontab，备份并保留无关任务，去重后写入。例如已确认使用支持 `-B` 的实现、目标频率为每 30 分钟时：

```cron
*/30 * * * * <ntpdate绝对路径> -B <已确认NTP服务器>
```

- 定时任务不将输出直接全部丢弃；明确日志去向与轮转策略。时区仅在用户指定后单独设置，不默认服务器必须使用 Asia/Shanghai。

验收：单一同步机制、有效来源和同步状态可查；仅写入 cron 但未观察到成功执行时标为“已配置，待验证执行”。

### 5.4 Vim 配置

内部入口：`server_ops.system_optimize_ops.optimize_vimrc`。当前仅将项目模板覆盖到 `/root/.vimrc`，没有下述备份合并和任意账号支持；目标或保护要求不满足时标为“内部功能待补齐”，不自行上传或写入替代配置。

先确认目标账号及其 home 目录，读取现有 `.vimrc`；不默认所有用户都配置 `/root/.vimrc`。备份后按差异合并，保留插件与已有个性配置。

建议基础内容：

```vim
set autoindent
set smartindent
set expandtab
set tabstop=4
set shiftwidth=4
set showmatch
set number
```

`set number` 放在 `.vimrc` 中，不能作为 shell 命令执行。`set paste` 适合需要时临时启用，不长期设置，否则影响自动缩进等编辑行为。仓库当前 `config/linux/.vimrc` 含 `set paste` 且没有 `set number`，因此不能直接覆盖后声称符合本文目标。

验收：目标用户的 Vim 实际加载上述选项，现有配置未被重复追加或未经确认覆盖。

## 6. 内部功能调用入口与执行边界

公开 CLI 入口为 `python cli.py server_ops <主机组或主机>`，是交互菜单，不是一键执行本文的流程。调用前仍需满足根目录环境要求。

| 能力 | 现有实现 | 执行前必须核对 |
| --- | --- | --- |
| 系统识别 | `utils.linux_distro.get_linux_distribution` | 不支持的发行版停止依赖操作，不伪装为 CentOS |
| 主机名：主菜单 1 | `server_ops.hostname_ops.manage_hostname` | 附带 hosts 写入必须另行确认 |
| 软件源只读检查 | `server_ops.pkg_ops.list_dnf_repos` | 复合查询限制见 4.2；禁止进入仓库增删改分支 |
| 软件升级：主菜单 2 → 1 | `server_ops.pkg_ops.upgrade_packages` | 合并命令及缺少事务预览等限制见 4.3 |
| 基础依赖/工具：主菜单 2 → 2/3 | `server_ops.pkg_ops.install_base_deps`、`install_base_tools` | 核对固定清单、dnf 支持和逐包验收 |
| 防火墙：主菜单 3 | `server_ops.firewall_ops.manage_firewall_selinux` | 仅用 `manage_firewalld` 的开启分支及 `list_rules`、`add_rules`；不得关闭或删除规则 |
| 内核与 limits：主菜单 4 | `server_ops.kernel_optimize_ops.kernel_optimize` | 子功能与写入限制见 4.6 |
| 磁盘：主菜单 5/8 | `server_ops.disk_partition_ops.manage_disk_partition`、`check_disk_status` | 创建调用 `create_lvm_and_mount`，固定 LVM 路径及保护缺口见 5.2 |
| 时间与 Vim：主菜单 6 → 1/2 | `server_ops.system_optimize_ops.configure_ntpdate`、`optimize_vimrc` | 固定时间源、时间跳变和覆盖行为见 5.3、5.4；不选禁用 SELinux |
| 改密、自定义时区等未接入项 | 当前主菜单无对应入口 | 标为“内部功能待补齐”，不临时实现 |

必须调用上述内部功能，不以直接调用 SSH 工具执行修改代替业务入口。已有菜单的内部确认不能代替展示后的用户确认；函数包含未确认副作用或不符合单命令规则时，暂停该功能并报告具体缺口。需要补齐时应修改原模块并验证后再恢复该项，不在初始化执行期间另写一套命令流程。本次仅调整文档，不声称已修复这些模块。

业务函数接受单个 `client`；顶层 CLI 与菜单按项目现有分发方式传入主机连接。不得将连接列表传给单主机函数，也不将这些函数拼成未经审查的一键初始化脚本。

## 7. 完成与汇报

每项记录调用的内部模块/函数，并标为：已满足而跳过、修改后验证通过、失败、未选择、不适用、待确认、内部功能待补齐或受规则限制。必要项检查完整且所有本次已批准变更均有验证依据，才可宣告本次范围完成；存在待办时不概括为“全部初始化成功”。

最终汇报包括：系统/架构、本次范围、各项变更与验证依据、备份路径（仅在受控会话中提供）、缺失软件、受限需求、需服务重启/系统重启的待办及启动挂载是否实测。不输出凭据，不将真实执行报告写入版本控制文件。

重复执行验收：软件源配置保持不变；相同目标不重复追加 fstab、cron 或 Vim 条目，不重复分区/格式化；对上次失败或状态未知的步骤，先重新检查现场再决策。

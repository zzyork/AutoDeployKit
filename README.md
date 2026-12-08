# AutoDeployKit

Linux 运维 CLI：初始化、部署、监控、巡检与云 DNS。

## 功能亮点

- 系统配置、防火墙、内核调优、磁盘与 SMART 检查。
- Nginx、MySQL、Redis、RabbitMQ 安装、Elasticsearch 7 单节点。
- Docker、Minio、Supervisor、JDK、Prometheus 与 exporter。
- 巡检报告；腾讯云、华为云、阿里云公网 DNS。

## 快速开始

参照 [主机示例](<hosts.example>)创建 `hosts`，填写分组、地址、`user`、`port` 及 `password`/`keyfile`：

```bash
python cli.py server_ops webservers
```

勿提交资产或凭据。远程修改须先展示并确认；禁止移动、删除、停止、关闭类操作，详见 [操作规则](<AGENTS.md>)。

## 安装说明

需 Python 3.15+；服务器需 SSH、相应 root/sudo 权限；RPM 系 Linux 支持范围以模块提示为准。

源码根目录执行：

```bash
python -m venv .venv
```

激活环境：Linux/macOS 用 `source .venv/bin/activate`；PowerShell 用 `.\.venv\Scripts\Activate.ps1`。

```bash
pip install -e .
```

云 DNS 另装 `pip install -e ".[cloud]"`，在项目根目录创建 `.env` 并填写所选厂商凭据（格式见 `python cli.py cloud_ops --help`）；启动时自动加载，已有环境变量优先，修改后重启。`.env` 已被 Git 忽略；无需 SSH。

## 使用示例

```bash
python cli.py --help                 # 模块列表
python cli.py cloud_ops --help       # 云服务用法
python cli.py server_check --help    # 巡检用法
python cli.py server_check webservers
python cli.py cloud_ops
```

其他模块：`middleware_ops`、`software_ops`、`monitor_ops`。主机参数支持组名、单个 IP、逗号分隔 IP 或 `all`。

防火墙可输入 `80/tcp,443/tcp,http`；添加、重载分别确认，重载影响全部永久配置。旧版软件需评估安全风险。

## 许可证

[木兰宽松许可证，第 2 版](<LICENSE>)。

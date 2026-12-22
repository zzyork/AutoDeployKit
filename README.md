# AutoDeployKit

Linux 运维 CLI。

## 功能亮点

- 系统调优、防火墙、磁盘与 SMART。
- Nginx、MySQL、Redis、RabbitMQ 安装、Elasticsearch 7 单节点。
- Docker、Minio、Supervisor、JDK、Prometheus 与 exporter。
- 巡检逐次保存报告并标记失败或跳过项；腾讯云、华为云、阿里云公网 DNS。

## 快速开始

按 [示例](hosts.example) 填写 `hosts` 的分组、地址、用户、端口和密码或密钥。

```bash
python cli.py server_ops webservers
```

勿提交资产或凭据。远程修改须展示并确认，禁止移动、删除、停止、关闭。见 [规则](AGENTS.md)。

## 安装说明

Python 3.15+，目标机需 SSH 和相应 root/sudo 权限。RPM 系统支持见模块提示。

在仓库根目录执行 `python -m venv .venv`。PowerShell 用 `.\.venv\Scripts\Activate.ps1` 激活，Linux/macOS 用 `source .venv/bin/activate`。再执行 `pip install -e .`。

云 DNS 另装 `pip install -e ".[cloud]"`，按下方帮助在根目录 `.env` 填写凭据，重启加载。环境变量优先，无需 SSH。

## 使用示例

```bash
python cli.py --help
python cli.py cloud_ops --help
python cli.py server_check --help
python cli.py server_check webservers
python cli.py cloud_ops
```

主机支持组名、IP、逗号分隔的 IP 或 `all`。

防火墙支持 `80/tcp,443/tcp,http`，添加和重载分别确认，重载影响全部永久配置。注意旧版软件风险。SSH 默认等待上限一小时，超时后远端任务可能仍运行。

## 许可证

[木兰宽松许可证，第 2 版](<LICENSE>)。

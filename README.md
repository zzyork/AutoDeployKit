# AutoDeployKit

Linux 运维 CLI，批量失败退出码 1。

## 功能亮点

- 调优、防火墙、磁盘、SMART、巡检和三云 DNS。
- Nginx、MySQL、Redis、RabbitMQ、Elasticsearch 7。
- Docker、MinIO、Supervisor、JDK、Prometheus 和 exporter。

## 快速开始

按 [示例](hosts.example) 填写 `hosts`。跳板机需指定用户或认证方式。

```bash
python cli.py server_ops webservers
```

跳板机和目标首次连接须核对 SHA256 指纹，输入 y 存入 `~/.ssh/known_hosts`。非交互须预置，换钥拒连。

勿提交资产或凭据。远程修改须展示并确认，配置替换见 [规则](AGENTS.md)。

## 安装说明

Python 3.15+，目标需 SSH、root 或免交互 sudo、GNU coreutils。命令不加载 profile。

`python -m venv .venv`。用 `.\.venv\Scripts\Activate.ps1` 或 `source .venv/bin/activate` 激活，再运行 `pip install -e .`。

云 DNS 另装 `pip install -e ".[cloud]"`，按帮助填写根目录 `.env`，重启加载。环境变量优先。

## 使用示例

```bash
python cli.py --help
python cli.py cloud_ops --help
python cli.py server_check webservers
```

启动目录的 `hosts` 支持逗号分隔组名或 IP、`all`。目标未匹配时整批中止，冲突时单选组。

`SERVER_CHECK_CONFIG` 可指定巡检 JSON，缺失用默认值，损坏中止。

防火墙添加和重载分别确认。命令默认限时一小时，超时后可能仍运行。

新建需硬链接，可能留存暂存文件。配置替换需两次确认及 GNU `mv --no-copy`，检测到冲突即中止。

## 许可证

[木兰宽松许可证，第 2 版](<LICENSE>)。

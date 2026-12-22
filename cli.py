import argparse
import importlib
import sys
import configparser
import shlex

from utils.output import print_error, print_warning
from utils.ssh_utils import close_ssh_client, ssh_connect

def _match_entries(pattern, filename):
    """
    Parse host pattern supporting:
    - IP addresses: 192.168.1.10, 192.168.1.10,192.168.1.11
    - Group names: webservers
    - All hosts: all
    """
    # Disable interpolation to allow raw '%' in host parameters
    config = configparser.ConfigParser(allow_no_value=True, delimiters=(" ",), interpolation=None)
    config.optionxform = str
    try:
        read_files = config.read(filename, encoding="utf-8")
    except configparser.Error:
        sys.exit("错误：hosts 格式错误，请检查分组、地址及重复条目")
    if not read_files:
        print_error(f"错误：未找到hosts文件：{filename}", log_output=False)
        sys.exit(1)

    sections = config.sections()
    tokens = [pattern] if pattern in sections else pattern.split(',')
    entries = []
    unmatched = []
    for token in dict.fromkeys(item.strip() for item in tokens if item.strip()):
        before = len(entries)
        if token == 'all' or token in sections:
            for section in (sections if token == 'all' else [token]):
                entries.extend((section, line) for line in config.items(section))
        else:
            matches = [(section, (token, config[section][token]))
                       for section in sections if token in config[section]]
            entries.extend(matches)
        if len(entries) == before:
            unmatched.append(token)
    if unmatched:
        print_error(f"错误：以下目标未匹配到主机，整批中止：{'、'.join(unmatched)}", log_output=False)
        sys.exit(1)
    return entries

def _resolve_hosts(pattern, filename):
    """
    Load hosts based on pattern (IP, group name, or 'all')
    """
    host_entries = _match_entries(pattern, filename)
    connections = {}
    for section, line in host_entries:
        host = line[0]
        if not host.strip() or "=" in host:
            sys.exit(f"错误：[{section}] 主机条目缺少有效的行首地址")
        params = {}
        if line[1]:
            try:
                param_string = line[1]
                # Use shlex.split() to properly handle quotes and spaces
                param_items = shlex.split(param_string)
                
                for item in param_items:
                    if '=' not in item:
                        raise ValueError("参数必须使用 key=value 格式")
                    k, v = item.split("=", 1)
                    if k == "proxy_key_file":
                        k = "proxy_keyfile"
                    if k.startswith("proxy") and k in params:
                        raise ValueError("重复代理参数")
                    if k == "keyfile":
                        params["key_file"] = v
                    else:
                        params[k] = v
            except ValueError:
                sys.exit(f"错误：[{section}] 主机 {host} 参数格式错误，请检查引号及 key=value 格式")

        missing = []
        if not params.get("user", "").strip():
            missing.append("用户名（user）")
        if not params.get("port", "").strip():
            missing.append("端口（port）")
        if not (params.get("password") or params.get("key_file", "").strip()):
            missing.append("密码或 SSH 密钥（password/keyfile）")
        if missing:
            sys.exit(f"错误：[{section}] 主机 {host} 缺少必填项：{'、'.join(missing)}")
        try:
            port = int(params["port"])
            if not 1 <= port <= 65535:
                raise ValueError("端口超出范围")
        except ValueError:
            sys.exit(f"错误：[{section}] 主机 {host} 的端口必须为 1–65535 的整数")

        connection = (params['user'], port, params.get('password'), params.get('key_file'),
                      params.get('vip') or host, params.get('proxy'), params.get('proxy_user'),
                      params.get('proxy_password'), params.get('proxy_keyfile'), params.get('proxy_port'))
        if host in connections:
            first_section, previous = connections[host]
            if previous != connection:
                sys.exit(f"错误：主机 {host} 在 [{first_section}] 和 [{section}] 的连接配置冲突，请指定单个分组")
            continue
        connections[host] = section, connection
        yield (section, line), {
            "host": host,
            "user": params.get("user"),
            "port": params.get("port"),
            "password": params.get("password"),
            "key_file": params.get("key_file"),
            "vip": params.get("vip"),
            "proxy": params.get("proxy"),
            "proxy_user": params.get("proxy_user"),
            "proxy_password": params.get("proxy_password"),
            "proxy_keyfile": params.get("proxy_keyfile"),
            "proxy_port": params.get("proxy_port"),
            "hostname": params.get("hostname"),
            "lan_ip": params.get("lan_ip"),
            "remark": params.get("remark"),
            "group": section  # Add group information
        }


def parse_host_pattern(pattern, filename="hosts"):
    return [entry for entry, _ in _resolve_hosts(pattern, filename)]


def load_hosts(pattern, filename="hosts"):
    hosts = [host for _, host in _resolve_hosts(pattern, filename)]
    if not hosts:
        print_error(f"错误：未找到匹配的主机模式：{pattern}", log_output=False)
        sys.exit(1)
    return hosts


def main():
    parser = argparse.ArgumentParser(
        description="AutoDeployKit：Linux 运维与云服务管理",
        epilog="使用 <模块> --help 查看该模块的用法。",
    )
    modules = parser.add_subparsers(dest="module_name", required=True, title="模块", metavar="模块")
    for name, description in (
        ("server_ops", "服务器初始化"),
        ("middleware_ops", "中间件管理"),
        ("software_ops", "软件管理"),
        ("monitor_ops", "监控管理"),
        ("server_check", "服务器巡检"),
    ):
        command = modules.add_parser(
            name, help=description, description=description,
            epilog=f"示例: %(prog)s webservers；%(prog)s all",
        )
        command.add_argument(
            "host_pattern", help="组名或 IP（多个用逗号分隔），或 all（读取 hosts 文件）",
        )
    modules.add_parser(
        "cloud_ops", help="云服务管理（无需主机参数）",
        description="公网 DNS 解析记录管理，无需主机参数、hosts 文件或 SSH。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''准备:
  源码根目录安装依赖: pip install -e ".[cloud]"
  在项目根目录创建 .env，填写所选厂商凭据（只需一家）:
    # 腾讯云
    TENCENTCLOUD_SECRET_ID='你的 SecretId'
    TENCENTCLOUD_SECRET_KEY='你的 SecretKey'
    # 阿里云
    ALIBABA_CLOUD_ACCESS_KEY_ID='你的 AccessKey ID'
    ALIBABA_CLOUD_ACCESS_KEY_SECRET='你的 AccessKey Secret'
    # 华为云
    HUAWEICLOUD_SDK_AK='你的 AK'
    HUAWEICLOUD_SDK_SK='你的 SK'
  启动时自动加载项目根目录 .env，已有环境变量优先；修改后重启程序。
  临时凭据另设对应令牌: TENCENTCLOUD_TOKEN / ALIBABA_CLOUD_SECURITY_TOKEN /
    HUAWEICLOUD_SDK_SECURITY_TOKEN
  华为云可选: HUAWEICLOUD_SDK_REGION（默认 cn-north-4）、
    HUAWEICLOUD_SDK_PROJECT_ID、HUAWEICLOUD_SDK_ENTERPRISE_PROJECT_ID（默认 0）

使用:
  %(prog)s
  菜单: 公网 DNS 解析记录管理 → 厂商 → 域名 → 查看/新增/修改/删除记录
  云账号需具备相应 DNS 权限；写操作先预览并要求确认，勿提交凭据。''',
    )
    args = parser.parse_args()
    module_name = args.module_name
    if module_name == "cloud_ops":
        from cloud_ops.main import run

        if run() is False:
            sys.exit(1)
        return

    host_pattern = args.host_pattern

    try:
        module = importlib.import_module(f"{module_name}.main")
    except ModuleNotFoundError:
        print_error(f"错误：找不到模块 {module_name}", log_output=False)
        sys.exit(1)
    except Exception as e:
        print_error(f"导入模块 {module_name}.main 出错: {e}", log_output=False)
        sys.exit(1)

    hosts = load_hosts(host_pattern)

    try:
        clients = []
        for entry in hosts:
            try:
                target_host = entry.get("vip") or entry['host']
                client = ssh_connect(target_host, entry['user'], entry.get("password"), entry.get("key_file"), entry.get("port"), entry.get("proxy"), entry.get("proxy_user"), entry.get("proxy_password"), entry.get("proxy_keyfile"), entry.get("proxy_port"))
                clients.append((entry['host'], client))
            except Exception as e:
                if isinstance(e, ValueError):
                    print_warning("请检查 SSH 地址、端口及跳板机认证配置", log_output=False)
                print_error(f"连接失败 {entry['host']}: {type(e).__name__}", log_output=False)

        failed = len(hosts) - len(clients)
        if failed:
            print_warning(f"连接成功 {len(clients)} 台，失败 {failed} 台", log_output=False)
        if not clients and module_name != "server_check":
            print_error("无可用连接，程序退出。", log_output=False)
            sys.exit(1)
        if module_name == 'server_check' and failed:
            result = module.run(clients, connection_failures=failed)
        else:
            result = module.run(clients)
        if result is False or failed:
            sys.exit(1)
    except Exception as exc:
        print_error(f"错误：模块 {module_name} 执行失败（{type(exc).__name__}）", log_output=False)
        sys.exit(1)
    finally:
        for _, client in clients:
            close_ssh_client(client)

if __name__ == "__main__":
    main()

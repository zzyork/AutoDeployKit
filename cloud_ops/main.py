"""云服务管理入口，无需主机清单或 SSH 连接。"""

from utils.menu_runner import run_menu

from .dns_manager import manage_dns

operations = {"1": ("公网 DNS 解析记录管理", manage_dns)}


def run() -> None:
    run_menu("云服务管理", operations)

"""云服务管理入口，无需主机清单或 SSH 连接。"""

from utils.menu_runner import run_menu
from utils.output import print_error

from .dns_manager import manage_dns
from .dns_providers import ENV_FILE

operations = {"1": ("公网 DNS 解析记录管理", manage_dns)}


def run() -> bool:
    from dotenv import load_dotenv

    try:
        with ENV_FILE.open(encoding="utf-8-sig") as stream:
            load_dotenv(stream=stream, override=False, interpolate=False)
    except FileNotFoundError:
        pass
    except (OSError, UnicodeError):
        print_error("无法读取项目根目录的 .env，请检查文件权限及 UTF-8 编码。")
        return False
    return run_menu("云服务管理", operations)

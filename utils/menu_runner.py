# utils/menu_runner.py
import inspect
from typing import Optional

from colorama import Fore, Style

from utils.output import print_error, print_info, print_warning

def run_menu(title: str, operations: dict, clients: Optional[list] = None):

    while True:
        print(Style.BRIGHT + Fore.BLUE + f"\n========== {title}菜单 ==========")
        for key, (desc, _) in operations.items():
            print(f"{key}. {desc}")
        print("0. 退出")

        try:
            choice = input(Fore.MAGENTA + "请输入操作编号: ").strip()
        except (KeyboardInterrupt, EOFError):
            print_info(f"输入中断，退出{title}。")
            break

        if choice == "0":
            print_info(f"退出{title}。")
            break
        if choice not in operations:
            print_warning("无效输入，请重新选择。")
            continue

        _, func = operations[choice]
        try:
            params = inspect.signature(func).parameters
        except (TypeError, ValueError):
            params = {}

        # 无主机操作与显式接收主机列表的操作均执行一次，复用同一异常处理。
        if clients is None or (len(params) == 1 and "clients" in params):
            try:
                if clients is None:
                    func()
                else:
                    func(clients)
            except Exception as e:
                print_error(f"执行失败：{e}")
            continue

        for hostname, client in clients:
            print_info(f"当前操作的服务器：[{hostname}]")
            try:
                func(client)
            except Exception as e:
                print_error(f"[{hostname}] 执行失败：{e}")

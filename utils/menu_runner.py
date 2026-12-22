# utils/menu_runner.py
import inspect
from collections.abc import Callable, Mapping

from colorama import Fore, Style
from paramiko import SSHClient

from utils.output import error_count, print_error, print_info, print_warning

def run_menu(
    title: str,
    operations: Mapping[str, tuple[str, Callable[..., object]]],
    clients: list[tuple[str, SSHClient]] | None = None,
) -> bool:
    success = True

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

        grouped = len(params) == 1 and "clients" in params
        if clients is None:
            targets = [(None, ())]
        elif grouped:
            targets = [(None, (clients,))]
        else:
            targets = [(host, (client,)) for host, client in clients]

        failed = 0
        for host, args in targets:
            if host:
                print_info(f"当前操作的服务器：[{host}]")
            before = error_count()
            try:
                result = func(*args)
            except Exception as exc:
                prefix = f"[{host}] " if host else ""
                if clients is not None and isinstance(exc, RuntimeError):
                    print_error(f"{prefix}执行失败：{exc}", log_output=False)
                else:
                    detail = str(exc) if clients is None else type(exc).__name__
                    print_error(f"{prefix}执行失败：{detail}")
                result = False
            if result is False or error_count() != before:
                failed += 1
        if failed:
            success = False
        if clients is not None and not grouped:
            print_info(f"本次操作成功 {len(targets) - failed} 台，失败 {failed} 台")
    return success

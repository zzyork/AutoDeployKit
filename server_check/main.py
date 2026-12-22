import datetime
import os
import sys
import re
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

from colorama import Fore

from server_check.common import DEFAULT_CONFIG, FAILED, SKIPPED, load_config
from server_check.docker import docker_status
from server_check.error_logs import log_error
from server_check.monitors import monitors
from server_check.network import network_info
from server_check.security import security_info
from server_check.server_info import server_info
from server_check.server_resources import system_resources
from server_check.services import service_status
from server_check.supervisor import supervisor_status
from utils.output import buffer_output, print_error, print_info, print_warning
from utils.ssh_utils import run_command


CHECK_HANDLERS = {
    "server_info": server_info,
    "system_resources": system_resources,
    "security_info": security_info,
    "service_status": service_status,
    "network_info": network_info,
    "docker_status": docker_status,
    "supervisor_status": supervisor_status,
    "log_error": log_error,
    "monitors": monitors,
}


def _safe_name(value):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', value).strip(' .')[:80] or 'unknown'


def inspect_server(ip, client, path, config):
    with buffer_output():
        print_info(f"当前操作的服务器：[{ip}]")
        alerts = []
        normal = []
        try:
            hostname, _, status = run_command(client, 'hostname')
            if status or not hostname.strip():
                raise ValueError('主机名为空或命令失败')
        except Exception as exc:
            hostname = 'unknown'
            alerts.append(f'{FAILED}主机名（{type(exc).__name__}）')

        now = datetime.datetime.now()
        group = sys.argv[2] if len(sys.argv) > 2 else 'ungrouped'
        directory = os.path.join(path, _safe_name(group), now.strftime('%Y%m'))
        name = f'{_safe_name(ip)}_{_safe_name(hostname)}_{now:%d_%H%M%S_%f}_{uuid.uuid4().hex}.md'
        filename = os.path.join(directory, name)
        try:
            os.makedirs(directory, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=directory) as work:
                body = os.path.join(work, 'body')
                with open(body, 'w', encoding='utf-8'):
                    pass
                checks = config.get('checks', DEFAULT_CONFIG['checks'])
                if not checks:
                    alerts.append(SKIPPED + '未配置检查项')
                for check in checks:
                    handler = CHECK_HANDLERS.get(check)
                    if not handler:
                        alerts.append(f'{SKIPPED}未知巡检项 {check}')
                        continue
                    try:
                        before = len(alerts)
                        handler(client, body, config, alerts)
                        if len(alerts) == before:
                            normal.append(check)
                    except Exception as exc:
                        alerts.append(f'{FAILED}{check}（{type(exc).__name__}）')
                        print_error(f'[{ip}] {check} 采集失败：{exc}')

                report = os.path.join(work, 'report')
                with open(report, 'w', encoding='utf-8') as f:
                    f.write(f"# 服务器巡检报告 - {hostname.strip()} ({ip})\n\n")
                    f.write(f"- 生成时间：`{now:%Y-%m-%d %H:%M:%S}`\n\n---\n\n## 风险摘要\n\n")
                    if any(item.startswith(FAILED) for item in alerts):
                        f.write('- ❌ **检查不完整，存在采集失败。**\n')
                    if normal and alerts:
                        f.write('- ✅ 检查正常：' + '、'.join(normal) + '\n')
                    if not alerts:
                        f.write('- ✅ 未发现达到告警阈值的风险项。\n')
                    for alert in alerts:
                        f.write(f'- {alert}\n')
                    f.write('\n---\n\n')
                    with open(body, encoding='utf-8') as source:
                        f.write(source.read())
                # 同一文件系统内原子发布，已有同名文件时拒绝覆盖。
                if os.name == 'nt':
                    os.rename(report, filename)
                else:
                    os.link(report, filename)
            print_info(f"[{ip}] 巡检完成，报告已生成：{filename}")
        except OSError as exc:
            print_error(f"[{ip}] 写入巡检报告失败：{exc}")


def choose_report_path(default_path):
    env_path = os.getenv("SERVER_CHECK_REPORT_DIR")
    if env_path:
        return env_path

    if sys.platform.startswith("win") and sys.stdin.isatty():
        try:
            import tkinter as tk
            from tkinter import filedialog

            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            path = filedialog.askdirectory(
                title="选择报告保存目录",
                initialdir=default_path,
                mustexist=False,
            )
            root.destroy()
            if path:
                return path
        except Exception as exc:
            print_warning(f"打开目录选择器失败，将使用默认目录：{exc}")

    if sys.stdin.isatty():
        path = input(Fore.MAGENTA + f"请输入报告保存目录 (默认: {default_path}): ").strip()
        if path:
            return path

    print_info("未提供报告目录，将使用默认地址: " + default_path)
    return default_path


def run(clients):
    default_path = "server_check/reporters"
    path = choose_report_path(default_path)
    config = load_config()
    print_info("报告将保存到: " + path + "\n")

    max_workers = int(os.getenv("MAX_WORKERS", str(min(len(clients), 5) or 1)))

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_ip = {executor.submit(inspect_server, ip, client, path, config): ip for ip, client in clients}
        for future in as_completed(future_to_ip):
            ip = future_to_ip[future]
            try:
                future.result()
            except Exception as exc:
                print_error(f"[{ip}] 执行失败：{exc}")

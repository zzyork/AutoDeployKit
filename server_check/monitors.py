import re
import shlex

from server_check.common import FAILED, SKIPPED, valid_service_state
from utils.ssh_utils import run_command


def monitors(client, filename, config=None, alerts=None):
    alerts = alerts if alerts is not None else []
    with open(filename, "a", encoding="utf-8") as f:
        exporters_out, _, code = run_command(client, "systemctl list-unit-files --type=service --no-legend --no-pager")
        if code or not exporters_out.strip():
            alerts.append(FAILED + 'exporter 服务列表')
            return
        exporters = [line.split()[0] for line in exporters_out.splitlines()
                     if line.strip() and 'exporter' in line.split()[0].lower()]
        f.write("## 九、监控状态\n\n")
        if not exporters:
            alerts.append(SKIPPED + '未安装 exporter')
            f.write("未找到任何已安装的 exporter。\n")
        for exporter in exporters:
            if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@-]*", exporter):
                alerts.append(FAILED + 'exporter 名称无效')
                continue
            status_out, _, status = run_command(client, f"systemctl is-active {shlex.quote(exporter)}")
            if not valid_service_state(status_out.strip(), status):
                alerts.append(FAILED + exporter + ' 状态')
                continue
            if status_out.strip() == "active":
                f.write(f"- **{exporter}：** ✅ 运行中\n")
            else:
                f.write(f"- **{exporter}：** ☐ 未运行\n")
                alerts.append(f"⚠️ **监控组件 {exporter}：** 未运行")
        f.write("\n")
    return None

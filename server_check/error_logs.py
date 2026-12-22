import shlex

from server_check.common import DEFAULT_CONFIG, FAILED, SKIPPED
from utils.output import _sensitive
from utils.ssh_utils import run_command


def _safe_excerpt(text):
    # 凭据可能跨行，整段隐藏以免留下续行。
    return '[含敏感字段，已省略整段日志]' if _sensitive.search(text) else text


def _collect_journal_errors(client, days, lines):
    cmd = f'journalctl --since "{days} days ago" -p err..alert --no-pager --quiet -n {lines}'
    return run_command(client, cmd)


def _collect_file_errors(client, path, lines):
    quoted_path = shlex.quote(path)
    _, err, status = run_command(client, f'test -f {quoted_path}')
    if status == 1 and not err:
        return None, '', 0
    if status:
        return '', err, status
    cmd = f"grep -aiE 'error|failed|fatal|panic|crit|critical|异常' -- {quoted_path}"
    # grep 的 1 表示无匹配。保留原来的远端行数限制及上游错误码。
    pipeline = f'set -o pipefail; {cmd} | tail -n {lines}'
    return run_command(client, 'bash -lc ' + shlex.quote(pipeline))


def log_error(client, filename, config=None, alerts=None):
    alerts = alerts if alerts is not None else []
    config = config or DEFAULT_CONFIG
    log_config = config.get("logs", {})
    days = max(1, int(log_config.get("days", 30)))
    lines = max(1, int(log_config.get("lines", 200)))
    log_paths = log_config.get("paths", DEFAULT_CONFIG["logs"]["paths"])
    journal_out, journal_err, journal_status = _collect_journal_errors(client, days, lines)

    with open(filename, "a", encoding="utf-8") as f:
        f.write("## 八、日志与系统错误\n\n")

    journal_title = f"systemd journal 错误日志（最近 {days} 天内，最近 {lines} 行）"
    if journal_status == 127 or journal_out == '__JOURNALCTL_NOT_FOUND__':
        alerts.append(SKIPPED + '未安装 journalctl')
        journal_content = '未安装 journalctl。'
    elif journal_status or journal_err:
        alerts.append(FAILED + 'journal 错误日志')
        journal_content = journal_err or f'退出码 {journal_status}'
    else:
        journal_content = '\n'.join(line for line in journal_out.splitlines() if line.strip() and
                                    not any(word in line.lower() for word in ('systemd-coredump', 'ldapdb_canonuser_plug_init', '-- no entries --')))
        if journal_content:
            alerts.append('⚠️ journal 匹配到错误日志')
        else:
            journal_content = '未匹配到 err..alert 级别日志。'

    with open(filename, "a", encoding="utf-8") as f:
        f.write(f"### {journal_title}\n\n```text\n")
        f.write(_safe_excerpt(journal_content) + "\n")
        f.write("```\n\n")

    for log_path in log_paths:
        file_out, file_err, file_status = _collect_file_errors(client, log_path, lines)
        title = f"文件日志扫描：{log_path}（关键字匹配最近 {lines} 行）"
        if file_out is None:
            alerts.append(SKIPPED + f'日志文件不存在 {log_path}')
            continue
        if file_err or file_status not in (0, 1) or (file_status and file_out):
            alerts.append(FAILED + f'日志文件 {log_path}')
            content = file_err or f'退出码 {file_status}'
        elif file_out.strip():
            alerts.append(f'⚠️ 日志匹配到错误关键字 {log_path}')
            content = file_out.strip()
        else:
            content = '文件存在，但未匹配到关键字日志。'
        with open(filename, "a", encoding="utf-8") as f:
            f.write(f"### {title}\n\n```text\n{_safe_excerpt(content)}\n```\n\n")

    with open(filename, "a", encoding="utf-8") as f:
        f.write("---\n\n")
    return None

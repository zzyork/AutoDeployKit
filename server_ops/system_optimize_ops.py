import hashlib
import os
import re
from server_ops.pkg_ops import confirmed_transaction
from utils.ssh_utils import run_command, check_result, change_preview
from utils.output import print_info, print_success, print_warning, print_error
from utils.file_utils import CONFIG_DIR, upload_file, upload_text, prepare_config, get_local_md5, get_remote_md5
from utils.choice import confirm_yes_no
from utils.menu_runner import run_menu

def _verify_cron(client, path, line):
    check_result(run_command(client, f'test -f {path}'))
    attrs = check_result(run_command(client, f"stat -c '%u %h %a' {path}"))[0]
    if attrs not in ('0 1 600', '0 1 640', '0 1 644'):
        raise RuntimeError('校时任务属主、链接数或权限异常')
    if check_result(run_command(client, f'cat {path}', strip_output=False))[0] != line:
        raise RuntimeError('校时任务内容不一致，请先核对')


def _verify_chrony(client):
    _, _, status = run_command(client, 'chronyc waitsync 6 0 0 2')
    if status:
        raise RuntimeError('chronyd 已运行，但尚未确认时钟同步，请检查时间源')
    for command in ('chronyc tracking', 'chronyc sources -v'):
        print_info(check_result(run_command(client, command))[0], log_output=False)
    print_success('chronyd 已同步')


def configure_ntpdate(client):
    server = 'ntp.aliyun.com'
    for service in ('chronyd', 'ntpd', 'systemd-timesyncd'):
        state, _, code = check_result(run_command(client, f'systemctl is-active {service}'), (0, 3, 4))
        if state == 'active' and not code:
            print_info(f'{service} 已运行，保留现有同步服务')
            if service == 'chronyd':
                _verify_chrony(client)
            return
        if state not in ('inactive', 'unknown'):
            raise RuntimeError(f'请先核对 {service} 状态')
    binary, _, missing = check_result(run_command(client, 'command -v ntpdate'), (0, 1))
    if missing:
        if not confirmed_transaction(client, 'install', 'chrony'):
            return
        path = '/etc/chrony.conf'
        content = check_result(run_command(client, f'cat {path}', strip_output=False))[0]
        if not re.search(r'(?m)^\s*(server|pool|peer)\s+', content):
            updated = content.rstrip('\n') + f'\nserver {server} iburst\n'
            print_info(f'拟在 {path} 末尾增加 server {server} iburst')
            plan = prepare_config(client, path, updated)
            if plan is None or plan.original.digest != hashlib.sha256(content.encode()).hexdigest():
                raise RuntimeError('chrony 配置发生变化，取消写入')
            upload_text(client, updated, path, sensitive=False, plan=plan)
        command = 'systemctl enable --now chronyd'
        if confirm_yes_no(change_preview(client, '按现有配置启用校时，可能调整系统时间，确认？', command), default=False):
            check_result(run_command(client, command))
            check_result(run_command(client, 'systemctl is-active chronyd'))
            _verify_chrony(client)
        return

    if binary not in ('/usr/sbin/ntpdate', '/usr/bin/ntpdate'):
        raise ValueError('无法确认 ntpdate 可执行路径')
    check_result(run_command(client, 'systemctl is-active crond'))
    cron, err, code = check_result(run_command(client, 'crontab -l', strip_output=False), (0, 1))
    if (code and (cron or err.strip().lower() != 'no crontab for root')) or (not code and err):
        raise RuntimeError('无法读取现有定时任务，取消写入')
    if any('ntpdate' in line for line in cron.splitlines() if not line.lstrip().startswith('#')):
        print_info('root 已有 ntpdate 定时任务，保留现有配置')
        return
    path = '/etc/cron.d/autodeploykit-ntpdate'
    command = f'{binary} -B {server}'
    line = f'0 3 * * * root {command}\n'
    if not check_result(run_command(client, f'test -L {path}'), (0, 1))[2]:
        raise RuntimeError('拒绝复用链接形式的定时任务')
    if not check_result(run_command(client, f'test -e {path}'), (0, 1))[2]:
        _verify_cron(client, path, line)
        print_info('每日校时任务已存在')
        return
    # cronie 可能拒绝多硬链接文件，单行任务用独占创建并核对权限与内容。
    write = f'dd of={path} conv=excl,fsync oflag=nofollow status=none'
    if not confirm_yes_no(change_preview(client, f'立即渐进校时并新建 {path}，确认？\n{line}', command, write), default=False):
        return
    latest = check_result(run_command(client, 'crontab -l', strip_output=False), (0, 1))
    if latest != (cron, err, code) or not check_result(run_command(client, f'test -e {path}'), (0, 1))[2]:
        raise RuntimeError('确认期间定时任务发生变化，取消校时')
    check_result(run_command(client, command))
    check_result(run_command(client, write, stdin_text=line))
    _verify_cron(client, path, line)
    print_success('已配置每日凌晨 3 点渐进校时')


def optimize_vimrc(client):
    print_info("优化 Vim 配置文件 ~/.vimrc ...")

    # 明确远程绝对路径，假设用 root 用户
    remote_vimrc_path = "/root/.vimrc"

    local_vimrc_path = os.path.join(CONFIG_DIR, "linux", ".vimrc")
    if not os.path.exists(local_vimrc_path):
        print_error(f"本地 .vimrc 文件不存在，请检查 {local_vimrc_path}")
        return False

    # 先用 md5 判断是否需要覆盖
    local_md5 = get_local_md5(local_vimrc_path)
    remote_md5 = get_remote_md5(client, remote_vimrc_path)

    if local_md5 == remote_md5:
        print_info("远程 .vimrc 已与本地配置一致，无需更新")
        return

    # 上传覆盖
    upload_file(client, local_vimrc_path, remote_vimrc_path, config=True)
    print_success("上传并覆盖了远程 ~/.vimrc 配置文件")

def disable_selinux(client):
    # 检查 SELinux 当前状态
    print_info("检查 SELinux 状态 ...")
    output, err, code = run_command(client, "getenforce")
    selinux_status = output.strip().lower()

    if code or err or selinux_status not in ["enforcing", "permissive", "disabled"]:
        print_error("无法确定 SELinux 状态，跳过处理")
        return False

    print_info(f"当前 SELinux 状态：{selinux_status}")
    if selinux_status == "disabled":
        print_success("SELinux 已处于关闭状态")
        return

    print_warning('保留 SELinux 当前策略')


operations = {
    "1": ("配置时钟同步", configure_ntpdate),
    "2": ("配置 vim", optimize_vimrc),
    "3": ("查看 SELinux 状态", disable_selinux),
}

def manage_system_optimize(clients):
    return run_menu("服务器初始化", operations, clients)

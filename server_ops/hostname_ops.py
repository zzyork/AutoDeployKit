import re
import shlex

from utils.ssh_utils import run_command, check_result, change_preview
from colorama import Fore
from utils.output import print_info, print_success, print_warning, print_error
from utils.choice import confirm_yes_no


HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)(?!-)[A-Za-z0-9-]{1,63}(?<!-)(?:\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))*$"
)


def is_valid_hostname(hostname):
    return bool(HOSTNAME_RE.fullmatch(hostname))

def manage_hostname(client):
    current_hostname, _, _ = check_result(run_command(client, "hostname"))

    current_hostname = current_hostname.strip()
    print_info(f"当前主机名: {current_hostname}")

    new_hostname = input(Fore.MAGENTA + "请输入要设置的新主机名（回车跳过）: ").strip()
    if new_hostname:
        if not is_valid_hostname(new_hostname):
            print_error("主机名格式非法：仅允许字母、数字、短横线和点，且每段不能以短横线开头或结尾")
            return False

        command = f'hostnamectl set-hostname {shlex.quote(new_hostname)}'
        if not confirm_yes_no(change_preview(client, '确认修改主机名？', command), default=False):
            return
        check_result(run_command(client, command))
        hostname, _, _ = check_result(run_command(client, "hostname"))
        if hostname.strip() != new_hostname:
            print_error("主机名回读不一致")
            return False
        print_success(f"主机名已设置为: {hostname}")
        
        hosts_line = f"127.0.0.1 {new_hostname}"
        if confirm_yes_no(change_preview(client, f'确认追加 {hosts_line}？', 'tee -a /etc/hosts'), default=False):
            check_result(run_command(client, "tee -a /etc/hosts", stdin_text=hosts_line + "\n"))
            hosts, _, _ = check_result(run_command(client, "cat /etc/hosts"))
            if hosts_line not in hosts.splitlines():
                print_error("hosts 回读校验失败")
                return False
            print_success("主机名已添加到/etc/hosts文件")
            print_info("当前/etc/hosts文件内容:\n" + hosts.strip(), log_output=False)
        else:
            print_warning("跳过添加主机名到/etc/hosts文件")
            
    else:
        print_warning("跳过设置主机名")
        return None

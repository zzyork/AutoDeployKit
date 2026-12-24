import hashlib
import uuid
import re
import shlex
from pathlib import Path
from string import Template

from colorama import Fore
from utils.ssh_utils import run_command, run_command_live, check_result, change_preview
from utils.output import print_info, print_success, print_warning, print_error
from utils.file_utils import CONFIG_DIR, prepare_config, upload_text
from utils.choice import confirm_yes_no, menu_choice

REPO_DIR_CANDIDATES = ["/etc/dnf.repos.d", "/etc/yum.repos.d"]
REPO_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
REPO_URL_RE = re.compile(r"^(https?|ftp|file)://[^\s]+$|^[A-Za-z0-9_./:-]+$")


def is_valid_repo_name(repo_name):
    return bool(REPO_NAME_RE.fullmatch(repo_name)) and ".." not in repo_name


def is_valid_repo_value(value):
    return "\n" not in value and "\r" not in value and bool(REPO_URL_RE.fullmatch(value))


def _repo_dirs(client):
    for directory in REPO_DIR_CANDIDATES:
        if not check_result(run_command(client, f'test -d {directory}'), (0, 1))[2]:
            yield directory


def list_repo_files(client):
    files = []
    for directory in _repo_dirs(client):
        cmd = f"find {directory} -maxdepth 1 -name '*.repo' -print0"
        result = check_result(run_command(client, cmd, strip_output=False))[0]
        for path in result.split('\0'):
            if not path:
                continue
            if not path.isprintable() or not path.startswith(directory + '/'):
                raise ValueError('软件源路径异常')
            if check_result(run_command(client, f'realpath -e -- {shlex.quote(path)}'))[0] != path:
                raise ValueError('软件源路径包含链接')
            check_result(run_command(client, f'test -f {shlex.quote(path)}'))
            files.append(path)
    return sorted(files)


def confirmed_transaction(client, operation, packages=''):
    if not packages.strip() and operation != 'upgrade':
        raise ValueError('安装和重装必须指定软件包')
    if operation not in ('upgrade', 'install', 'reinstall') or any(
            not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.+-]*', name) or '..' in name
            for name in packages.split()):
        raise ValueError('无效的软件包事务')
    command = shlex.join(['env', 'LC_ALL=C', 'dnf', '--setopt=install_weak_deps=False',
                          operation, *packages.split()])
    preview = command + ' --assumeno'
    if not confirm_yes_no(change_preview(client, '预览会刷新缓存，确认查询？', preview), default=False):
        return
    output, error, status = check_result(run_command(client, preview), (0, 1))
    print_info(output + '\n' + error, log_output=False)
    if status == 0 and 'Nothing to do.' in output and not error:
        print_info('没有待执行的软件包变更')
        return True
    transaction = output.partition('Dependencies resolved.')[2]
    summary = transaction.partition('Transaction Summary')[2].partition('Total')[0]
    if (status != 1 or 'Operation aborted.' not in output + error
            or not re.search(r'(?m)^\s*(Install|Upgrade|Reinstall)\s+\d+', summary)
            or re.search(r'(?i)remov|eras|replac|obsolet|downgrad', output + error)):
        raise RuntimeError('无法确认事务安全性或包含移除、替换、降级，已中止')
    execute = command + ' -y'
    if not confirm_yes_no(change_preview(client, '核对包清单及服务影响，确认复查后执行？', preview, execute), default=False):
        return
    latest, errors, code = run_command(client, preview)
    if (code != status or errors != error
            or re.search(r'(?i)remov|eras|replac|obsolet|downgrad', latest)
            or latest.partition('Dependencies resolved.')[2] != transaction):
        raise RuntimeError('软件包事务发生变化，取消执行')
    check_result(run_command_live(client, execute))
    return True


def upgrade_packages(client):
    return confirmed_transaction(client, 'upgrade')


def _install_packages(client, packages):
    if not confirmed_transaction(client, 'install', packages):
        return
    # DNF 可能将 vim 等名称解析为提供该能力的其他软件包。
    for name in packages.split():
        output, _, status = run_command(client, f'rpm -q --whatprovides {name}')
        if status or not output.strip():
            raise RuntimeError(f'无法确认已安装 {name}，请核对软件包事务结果')
    print_success('基础软件包逐项验证通过')
    return True


def install_base_deps(client):
    deps = "unzip zip vim git net-tools lrzsz bind-utils dos2unix sysstat irqbalance tree nmap iptraf gcc gcc-c++ rsync net-snmp openssh-clients lvm2 wget bc glibc-headers python3 telnet"
    print_info("正在安装基础依赖软件包 ...")
    return _install_packages(client, deps)

def install_base_tools(client):
    tools = "htop iotop tar make ntpdate lsof"
    print_info("正在安装基础工具软件包 ...")
    return _install_packages(client, tools)

def list_dnf_repos(client):
    repos = {}
    for path in list_repo_files(client):
        content, error, _ = check_result(run_command(client, f'cat -- {shlex.quote(path)}', strip_output=False))
        if error:
            raise RuntimeError(f'读取软件源 {path} 异常，取消操作')
        current = None
        for index, line in enumerate(content.splitlines()):
            stripped = line.strip()
            if stripped.startswith('['):
                section = re.fullmatch(r'\[([^\]]+)\]\s*(?:[#;].*)?', stripped)
                if not section or not is_valid_repo_name(section[1]):
                    raise ValueError(f'{path} 第 {index + 1} 行源名称异常')
                name = section[1]
                if name in repos:
                    raise RuntimeError(f"重复软件源 [{name}]：{repos[name]['file']} 和 {path}")
                current = {'file': path, 'content': content, 'baseurl': None, 'mirrorlist': None}
                repos[name] = current
                address = None
                in_address = False
            elif not stripped or stripped.startswith(('#', ';')):
                continue
            elif current is None:
                raise ValueError(f'{path} 第 {index + 1} 行缺少软件源分段')
            else:
                option = re.match(r'(baseurl|mirrorlist|metalink)\s*=\s*(.*)', stripped, re.I)
                if option:
                    if address:
                        raise ValueError(f'{path} 中源地址不唯一，取消操作')
                    address = option[1].lower()
                    in_address = True
                    if address != 'metalink':
                        current[address] = option[2]
                        current['line'] = index
                elif re.match(r'[A-Za-z0-9_.-]+\s*=', stripped):
                    in_address = False
                elif not line[0].isspace() or in_address:
                    raise ValueError(f'{path} 中存在多行源地址，取消操作')
    return repos


def modify_dnf_repo_url(client, repo_name, repos):
    info = repos.get(repo_name, {})
    if 'line' not in info:
        print_error('没有可修改的 baseurl 或 mirrorlist')
        return False
    url = input(Fore.MAGENTA + f'请输入 {repo_name} 的新 URL: ' + Fore.RESET).strip()
    if not url:
        return
    if not is_valid_repo_value(url):
        raise ValueError('URL 格式非法')
    path = info['file']
    content = info['content']
    lines = content.splitlines(keepends=True)
    index = info['line']
    line = lines[index]
    key, old = line.split('=', 1)
    lines[index] = key + '=' + url + old[len(old.rstrip('\r\n')):]
    updated = ''.join(lines)
    if updated == content:
        return
    print_info(f'{path} [{repo_name}] {key.strip()} 将改为输入的新地址（已隐藏）', log_output=False)
    plan = prepare_config(client, path, updated, sensitive=True)
    if plan is None or plan.original.digest != hashlib.sha256(content.encode()).hexdigest():
        raise RuntimeError('软件源内容已变化，请刷新')
    backup = path + '.bak.' + uuid.uuid4().hex
    command = shlex.join(['cp', '-pT', '--', path, backup])
    if not confirm_yes_no(change_preview(client, '确认备份并应用已确认的变更？', command), default=False):
        return
    if list_dnf_repos(client) != repos:
        raise RuntimeError('确认期间软件源发生变化，请刷新')
    check_result(run_command(client, command))
    digest = check_result(run_command(client, f'sha256sum -- {shlex.quote(backup)}'))[0]
    if not digest or digest.split()[0] != plan.original.digest:
        raise RuntimeError('备份内容不一致，取消变更')
    upload_text(client, updated, path, sensitive=True, plan=plan)
    if list_dnf_repos(client).get(repo_name, {}).get('content') != updated:
        raise RuntimeError('修改后软件源配置核对失败')
    print_success(f'{repo_name} 的 URL 已更新')


def add_dnf_repo(client):
    print_info("添加新的dnf源")
    
    # 获取用户输入
    repo_name = input(Fore.MAGENTA + "请输入dnf源名称: " + Fore.RESET).strip()
    if not repo_name:
        print_warning("dnf源名称不能为空")
        return
    if not is_valid_repo_name(repo_name):
        print_error("dnf源名称非法：仅允许字母、数字、下划线、点和短横线，且不能包含 '..'")
        return False
    
    repo_url = input(Fore.MAGENTA + "请输入dnf源URL: " + Fore.RESET).strip()
    if not repo_url:
        print_warning("dnf源URL不能为空")
        return
    if not is_valid_repo_value(repo_url):
        print_error("dnf源URL非法：不允许空白、换行或不受支持的协议")
        return False
    
    enabled = input(Fore.MAGENTA + "是否启用此dnf源? (1/0) [默认1]: " + Fore.RESET).strip()
    if not enabled:
        enabled = "1"
    if enabled not in {"0", "1"}:
        print_error("enabled 只能为 0 或 1")
        return False
    
    gpgcheck = input(Fore.MAGENTA + "是否启用GPG检查? (1/0) [默认0]: " + Fore.RESET).strip()
    if not gpgcheck:
        gpgcheck = "0"
    if gpgcheck not in {"0", "1"}:
        print_error("gpgcheck 只能为 0 或 1")
        return False
    
    gpgkey = input(Fore.MAGENTA + "请输入GPG密钥URL (可选): " + Fore.RESET).strip()
    if not gpgkey:
        gpgkey = ""
    elif not is_valid_repo_value(gpgkey):
        print_error("GPG密钥URL非法：不允许空白、换行或不受支持的协议")
        return False
    
    # 准备变量
    variables = {
        "repo_name": repo_name,
        "repo_url": repo_url,
        "enabled": enabled,
        "gpgcheck": gpgcheck,
        "gpgkey": gpgkey
    }
    
    directory = next(_repo_dirs(client), None)
    if not directory:
        raise RuntimeError('未找到 DNF 或 YUM 软件源目录')
    path = f'{directory}/{repo_name}.repo'
    template = Template(Path(CONFIG_DIR, 'linux', 'temp.repo').read_text(encoding='utf-8'))
    content = template.substitute(variables)
    preview = template.substitute(variables, repo_url='<已隐藏>', gpgkey='<已隐藏>' if gpgkey else '')
    if not confirm_yes_no(change_preview(client, f'确认新建 {path}？\n{preview}'), default=False):
        return
    if repo_name in list_dnf_repos(client):
        raise ValueError(f'软件源 [{repo_name}] 已存在')
    upload_text(client, content, path, plan=None)
    if list_dnf_repos(client).get(repo_name, {}).get('content') != content:
        raise RuntimeError('新增后软件源配置核对失败')
    print_success(f'已添加 {path}')
    if confirm_yes_no(change_preview(client, '确认刷新缓存？', 'dnf makecache'), default=False):
        check_result(run_command_live(client, 'dnf makecache'))


def delete_dnf_repo(client):
    print_error('禁止删除软件源或配置文件')
    return False


def prompt_menu_input(prompt_message):
    try:
        return input(prompt_message).strip()
    except (KeyboardInterrupt, EOFError):
        print_warning("输入中断，返回上一级")
        return "0"

def manage_dnf_repos(client):
    while True:
        repos = list_dnf_repos(client)
        print("\n==========Yum源管理选项==========")
        print("1. 新增dnf源")
        print("2. 修改dnf源URL")
        print("0. 返回")

        choice = menu_choice("请选择操作编号: ", valid_choices=['1', '2', '0'], default="0")

        if choice == "1":
            if add_dnf_repo(client) is False:
                return False
        elif choice == "2":
            repo_names = list(repos.keys())
            print_info("repo列表：")
            for i, name in enumerate(repo_names, 1):
                print(f"{i}. {name}")
            
            choice = prompt_menu_input(Fore.MAGENTA + "请选择要修改的dnf源编号: " + Fore.RESET)
            if choice == "0":
                continue
            try:
                index = int(choice) - 1
            except ValueError:
                print_warning("请输入有效的编号")
                continue
            if 0 <= index < len(repo_names):
                if modify_dnf_repo_url(client, repo_names[index], repos) is False:
                    return False
            else:
                print_warning("无效的编号")
        elif choice == "0":
            break
        else:
            print_warning("无效选项，请重新输入")

def manage_packages(client):
    actions = {
        "1": upgrade_packages,
        "2": install_base_deps,
        "3": install_base_tools,
        "4": manage_dnf_repos,
    }
    while True:
        print("==========软件包管理选项==========")
        print("1. 升级所有软件包")
        print("2. 安装基础依赖包")
        print("3. 安装基础工具包")
        print("4. 管理dnf源")
        print("0. 返回")

        choice = menu_choice("请选择操作编号: ", valid_choices=[*actions, '0'], default="0")

        if choice == "0":
            break
        if actions[choice](client) is False:
            return False

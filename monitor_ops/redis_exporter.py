import os
import re
from pathlib import Path
from string import Template
from getpass import getpass

from colorama import Fore

from utils.file_utils import CONFIG_DIR, get_stable_version, upload_text, format_systemd_env_value, upload_file_with_vars, remote_download_or_upload
from utils.output import print_info, print_error, print_success
from utils.ssh_utils import run_command, run_command_live, check_result, change_preview
from utils.server_utils import is_valid_ip, listen_query, tcp_port
from utils.software_check import verify_enabled, verify_started, verify_version, verify_unit
from utils.choice import confirm_yes_no


DEFAULT_EXPORTER_PORT = 9121
INSTALL_DIR = "/usr/local/redis-exporter"
SERVICE_NAME = "redis-exporter"


def _listening(client, port):
    out, err, status = run_command(client, listen_query(port))
    if status or err:
        raise RuntimeError('无法检查监听端口')
    return bool(out.strip())


def install_redis_exporter(client):
    out, err, code = check_result(run_command(client, f'{INSTALL_DIR}/redis_exporter --version'), (0, 127))
    if code == 0:
        print_info(f'redis_exporter 已安装：{out or err}')
        return
    status, version = get_stable_version('https://api.github.com/repos/oliver006/redis_exporter/tags?page=1&per_page=5')
    if status or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
        print_error('无法确定 redis_exporter 稳定版')
        return False
    if not check_result(run_command(client, f'test -e {INSTALL_DIR}'), (0, 1))[2]:
        print_error('安装路径已存在，请核对已有部署')
        return False
    host = input(Fore.MAGENTA + '请输入 Redis 地址：').strip()
    if not is_valid_ip(host) or '%' in host:
        print_error('请输入有效的 Redis IP 地址')
        return False
    port = tcp_port(input('请输入 Redis 端口（默认 6379）：').strip() or '6379')
    listen = DEFAULT_EXPORTER_PORT
    try:
        while _listening(client, listen):
            listen = tcp_port(input(f'{listen} 已占用，请输入新的监听端口：').strip())
    except RuntimeError:
        print_error('监听端口检查失败，取消安装')
        return False
    password = getpass('请输入 Redis 监控密码：')
    if not password or '\x00' in password:
        print_error('Redis 密码无效')
        return False
    env = 'REDIS_PASSWORD=' + format_systemd_env_value(password) + '\n'
    variables = {
        'REDIS_HOST': f'[{host}]' if ':' in host else host,
        'REDIS_PORT': port,
        'ENV_FILE': INSTALL_DIR + '/redis-exporter.env',
        'EXPORTER_PORT': listen,
    }
    template = Path(CONFIG_DIR, 'prometheus', 'redis-exporter.service')
    unit = Template(template.read_text(encoding='utf-8')).substitute(variables)
    target = f'/etc/systemd/system/{SERVICE_NAME}.service'
    archive = f'redis_exporter-v{version}.linux-amd64.tar.gz'
    url = f'https://github.com/oliver006/redis_exporter/releases/download/v{version}/{archive}'
    package = '/usr/local/src/' + archive
    commands = [f'mkdir -m 755 -- {INSTALL_DIR}',
                f'tar --no-same-owner --strip-components=1 -xzf {package} -C {INSTALL_DIR}']
    actions = ['systemctl daemon-reload', f'systemctl enable --now {SERVICE_NAME}']
    print_info(change_preview(client, f"下载 {url} 到 {package}\n{variables['ENV_FILE']} (0600)\n"
                              f'REDIS_PASSWORD=<已隐藏>\n{target}\n{unit}', *commands, *actions), log_output=False)
    if not confirm_yes_no('确认安装并启动 redis_exporter？', default=False):
        return
    if not remote_download_or_upload(client, url, os.path.join('packages', archive), package, manifest='sha256sums.txt'):
        return False
    for command in commands:
        check_result(run_command_live(client, command))
    out, err, _ = check_result(run_command(client, f'{INSTALL_DIR}/redis_exporter --version'))
    verify_version(out or err, version)
    upload_text(client, env, variables['ENV_FILE'], sensitive=True, plan=None)
    attrs = check_result(run_command(client, f"stat -c '%u %a' -- {variables['ENV_FILE']}"))[0]
    if attrs != '0 600':
        raise RuntimeError('Redis Exporter 密码文件必须由 root 持有且权限为 0600')
    upload_file_with_vars(client, template, target, variables)
    if _listening(client, listen):
        raise RuntimeError(f'安装期间端口 {listen} 已被占用，取消启动')
    check_result(run_command(client, actions[0]))
    verify_unit(client, SERVICE_NAME)
    check_result(run_command(client, actions[1]))
    verify_enabled(client, SERVICE_NAME)
    verify_started(client, SERVICE_NAME, (listen,))
    print_success(f'redis_exporter 正在监听端口 {listen}')
    return True


def manage_redis_exporter(client):
    try:
        return install_redis_exporter(client)
    except RuntimeError as exc:
        print_error(f'redis-exporter 安装未完成：{exc}', log_output=False)
        return False

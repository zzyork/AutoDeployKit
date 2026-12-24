import os

from colorama import Fore
from paramiko import SSHClient

from utils.file_utils import CONFIG_DIR, get_stable_version, upload_file_with_vars, remote_download_or_upload
from utils.software_check import verify_enabled, verify_started, verify_unit
from utils.output import print_info, print_error, print_warning, print_success
from utils.ssh_utils import run_command, run_command_live, check_result
from monitor_ops import require_amd64, check_start_port, exporter_package, unpack_exporter
from utils.choice import confirm_yes_no
from utils.server_utils import listen_query, tcp_port


DEFAULT_EXPORTER_PORT = 8100
INSTALL_DIR = "/usr/local/node-exporter"
SERVICE_NAME = "node-exporter"


def _path_exists(client, path):
    _, _, code = check_result(run_command(client, f"test -e {path}"), (0, 1))
    return code == 0


def _get_installed_version(client, binary):
    out, err, code = check_result(run_command(client, binary + ' --version'), (0, 127))
    return (out or err).strip() if code == 0 else ''


def _pick_listen_port(client, default_port=DEFAULT_EXPORTER_PORT):
    port = str(default_port)
    while True:
        out, _, _ = check_result(run_command(client, listen_query(port)))
        if not out.strip():
            return port
        port = input(Fore.MAGENTA + f"⚠ {port}端口被占用，请重新输入监听端口: ").strip()
        port = str(tcp_port(port))


def _check_metrics(client, port):
    command = f"curl -fsS --max-time 5 http://127.0.0.1:{port}/metrics"
    output, _, code = run_command(client, command)
    return code == 0 and any(line.startswith('node_exporter_build_info{') for line in output.splitlines())


def install_node_exporter(client: SSHClient) -> bool | None:
    binary = f'{INSTALL_DIR}/node_exporter'
    if _path_exists(client, INSTALL_DIR):
        version = _get_installed_version(client, binary)
        if not version:
            raise RuntimeError(f'安装目录已存在，无法确认 {binary} 的版本')
        print_info(f'当前版本信息: {version.splitlines()[0]}')
        if not confirm_yes_no('是否仅更新 node-exporter 的 systemd 配置？', default=False):
            return
    else:
        installed = _get_installed_version(client, 'node_exporter')
        if installed:
            print_info(f'PATH 中已有 {installed.splitlines()[0]}')
            if not confirm_yes_no(f'是否另行安装到 {INSTALL_DIR}？', default=False):
                return

        require_amd64(run_command(client, 'uname -m'))
        status, stable_version = get_stable_version(
            'https://api.github.com/repos/prometheus/node_exporter/tags?page=1&per_page=5')
        if status != 0:
            print_error('获取 node_exporter 最新版本失败')
            print_warning(stable_version)
            return False
        if not confirm_yes_no(f'是否安装 node_exporter {stable_version}？', default=False):
            return

        archive = f'node_exporter-{stable_version}.linux-amd64.tar.gz'
        url, local_path, remote_path, commands = exporter_package(
            'prometheus/node_exporter', stable_version, archive, INSTALL_DIR
        )
        downloaded = remote_download_or_upload(client, url, local_path, remote_path, manifest='sha256sums.txt')
        if not downloaded:
            return downloaded
        unpack_exporter(
            client, commands, f'{INSTALL_DIR}/node_exporter', stable_version, run_command_live, run_command
        )
        if not confirm_yes_no('是否自动配置systemd守护？', default=False):
            print_info('已跳过服务配置和启动检查')
            return

    listen_port = _pick_listen_port(client)
    local_path = os.path.join(CONFIG_DIR, 'prometheus', 'node-exporter.service')
    remote_path = f'/etc/systemd/system/{SERVICE_NAME}.service'
    upload_file_with_vars(client, local_path, remote_path, {'PORT': listen_port})
    check_result(run_command(client, 'systemctl daemon-reload'))
    verify_unit(client, SERVICE_NAME)
    if confirm_yes_no('是否启动node-exporter服务？', default=False):
        check_start_port(listen_port, run_command(client, listen_query(listen_port)))
        check_result(run_command(client, f'systemctl start {SERVICE_NAME}'))
        verify_started(client, SERVICE_NAME, (listen_port,))
        if not _check_metrics(client, listen_port):
            raise RuntimeError('node-exporter 指标端点未返回构建信息')
        print_success(f'node-exporter 端口 {listen_port} 和指标验证通过')
    if confirm_yes_no('是否设置node-exporter开机自启？', default=False):
        check_result(run_command(client, f'systemctl enable {SERVICE_NAME}'))
        verify_enabled(client, SERVICE_NAME)
    print_info('请将 node-exporter 的指标端口添加到 Prometheus 配置中')
    

def manage_node_exporter(client: SSHClient) -> bool | None:
    return install_node_exporter(client)

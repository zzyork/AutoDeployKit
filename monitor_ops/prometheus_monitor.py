import os
import re

from colorama import Fore

from utils.file_utils import CONFIG_DIR, get_stable_version, upload_file_with_vars, remote_download_or_upload
from utils.output import print_info, print_error, print_warning, print_success
from utils.ssh_utils import run_command, run_command_live
from utils.choice import confirm_yes_no


def install_prometheus(client):
    try:
        _install_prometheus(client)
    except Exception as exc:
        print_error(f'Prometheus 安装未完成：{exc}')


def _install_prometheus(client):
    output, err, status = run_command(client, 'prometheus --version')
    if status == 0 and (output or err):
        print_info('已安装：' + (output or err).splitlines()[0])
        return
    if status not in (0, 127):
        print_error('Prometheus 版本检测失败')
        return
    status, stable_version = get_stable_version("https://api.github.com/repos/prometheus/prometheus/tags?page=1&per_page=5")
    if status or not re.fullmatch(r'\d+\.\d+\.\d+', stable_version):
        print_error('获取 Prometheus 版本失败：' + stable_version)
        return
    print_info("Prometheus最新发行版为：" + stable_version)
    if not confirm_yes_no("是否安装？", default=False):
        print_warning("→ 已跳过安装")
        return None
    default_install_path = "/usr/local/prometheus" + '.'.join(stable_version.split('.')[:2])
    install_path = input(Fore.MAGENTA + f"请输入Prometheus安装目录 (默认: {default_install_path}): ").strip()
    if not install_path:
        install_path = default_install_path
    print_info("Prometheus将安装到: " + install_path + "\n")
    
    default_data_dir = "/data/prometheus"
    data_dir = input(Fore.MAGENTA + f"请输入Prometheus数据目录 (默认: {default_data_dir}): ").strip()
    if not data_dir:
        data_dir = default_data_dir
    if any(not re.fullmatch(r'(?:/[\w.+-]+)+/?', p) or '..' in p.split('/') for p in (install_path, data_dir)):
        print_error('请输入有效的绝对目录')
        return
    print_info("Prometheus数据目录: " + data_dir)

    print_info("开始安装Prometheus " + stable_version + "......\n")

    print_info("检查GO语言环境......")
    go_version_output,error , go_version_status = run_command(client, "go version")
    if go_version_status == 0:
        print_success("GO语言环境已存在。\n")
        print_info(f"当前Go版本: {go_version_output.strip()}\n")
    else:
        print_info("GO语言环境不存在，开始安装")
        output, status = run_command_live(client, "dnf install -y go")
        if status == 0:
            go_version_output,_ , go_version_status = run_command(client, "go version")
            if go_version_status or not go_version_output:
                print_error('Go 安装后验证失败')
                return
            print_info(f"当前Go版本: {go_version_output.strip()}\n")
        else:
            print_error("GO语言环境安装失败，中止安装")
            return None

    print_info("开始下载Prometheus最新发行版")
    local_path = os.path.join("packages", "prometheus-" + stable_version + ".linux-amd64.tar.gz")
    url = "https://github.com/prometheus/prometheus/releases/download/v" + stable_version + "/prometheus-" + stable_version + ".linux-amd64.tar.gz"
    remote_path = "/usr/local/src/prometheus-" + stable_version + ".linux-amd64.tar.gz"

    if not remote_download_or_upload(client, url, local_path, remote_path, failure_message="本地上传失败，中止安装"):
        print_error('Prometheus 安装包获取失败')
        return None

    cmds = [
        "mkdir " + install_path,
        f"tar zxf {remote_path} --strip-components=1 -C {install_path}",
        "ln -fs " + install_path + "/prometheus /usr/local/bin/prometheus",
        "ln -fs " + install_path + "/promtool /usr/local/bin/promtool"
    ]

    for cmd in cmds:
        if run_command(client, cmd)[2]:
            print_error(f'Prometheus 安装失败：{cmd}')
            return
    output, err, status = run_command(client, install_path + '/prometheus --version')
    if status or stable_version not in (output + err):
        print_error('Prometheus 安装版本验证失败')
        return
    print_success('Prometheus 程序已安装：' + stable_version)
    if confirm_yes_no("是否配置systemd守护进程？", default=False):
        if run_command(client, 'mkdir -p ' + data_dir)[2]:
            print_error('创建 Prometheus 数据目录失败：' + data_dir)
            return
        variables = {'PROMETHEUS_INSTALL_PATH': install_path, 'PROMETHEUS_DATA_PATH': data_dir}
        if upload_file_with_vars(client, os.path.join(CONFIG_DIR, 'prometheus', 'prometheus.service'),
                                 '/etc/systemd/system/prometheus.service', variables, force=True) is False:
            print_error('Prometheus 服务文件上传失败')
            return
        if run_command(client, 'systemctl daemon-reload')[2]:
            print_error('Prometheus 服务文件已上传，daemon-reload 失败')
            return
        print_success('systemd 守护进程配置完成')
    else:
        print_warning('已跳过 systemd 配置')

    if confirm_yes_no("是否配置开机自启动？", default=False):
        if run_command(client, 'systemctl enable prometheus')[2]:
            print_error('Prometheus 开机自启动配置失败')
            return
        print_success('开机自启动配置完成')
    if confirm_yes_no("是否启动Prometheus服务？", default=False):
        if run_command(client, 'systemctl start prometheus')[2]:
            print_error('Prometheus 服务启动失败')
            return
        state, _, status = run_command(client, 'systemctl is-active prometheus')
        if status or state.strip() != 'active':
            print_error('Prometheus 启动后状态验证失败')
            return
        print_success('Prometheus服务启动完成')


def manage_prometheus(client):
    install_prometheus(client)

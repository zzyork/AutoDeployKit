import json
import re
import os
from utils.file_utils import CONFIG_DIR, upload_file, get_stable_version, remote_download_or_upload
from utils.output import print_info, print_error, print_success
from utils.ssh_utils import run_command, run_command_live, check_result
from utils.choice import confirm_yes_no, menu_choice
from utils.software_check import verify_enabled, verify_started, verify_unit

def _version(client, binary, *, required=False):
    for path in (f'/usr/bin/{binary}', f'/usr/local/bin/{binary}', binary):
        out, _, code = check_result(run_command(client, path + ' -v'), (0, 127))
        if code == 0:
            match = re.search(r'\d+\.\d+\.\d+', out)
            if not match:
                raise RuntimeError(f'{binary} 版本格式异常')
            return match[0]
    if required:
        raise RuntimeError(f'{binary} 安装后检测失败')
    return ''


def install_docker(client):
    if _version(client, 'docker'):
        print_info('已检测到 Docker，跳过重复安装')
        return
    status, stable_version = get_stable_version('https://download.docker.com/linux/static/stable/x86_64/')
    if status:
        print_error(stable_version)
        return False
    if not confirm_yes_no(f'是否安装 Docker {stable_version}？', default=False):
        return

    filename = f'docker-{stable_version}.tgz'
    url = f'https://download.docker.com/linux/static/stable/x86_64/{filename}'
    local_path = os.path.join('packages', filename)
    remote_path = '/usr/local/src/' + filename
    downloaded = remote_download_or_upload(client, url, local_path, remote_path)
    if not downloaded:
        return downloaded

    directory = '/usr/local/src/docker-' + stable_version
    cmds = [
        f'mkdir -m 755 -- {directory}',
        f'tar --no-same-owner --strip-components=1 -xzf {remote_path} -C {directory}',
        f'cp -- {directory}/* /usr/bin/',
    ]

    for cmd in cmds:
        check_result(run_command_live(client, cmd))

    current_version = _version(client, 'docker', required=True)
    if current_version != stable_version:
        raise RuntimeError(f'Docker 版本不符，预期 {stable_version}，实际 {current_version}')
    if confirm_yes_no("是否自动配置 daemon.json 配置文件？", default=False):
        local_path = os.path.join(CONFIG_DIR, "docker", "daemon.json")
        try:
            with open(local_path, encoding="utf-8") as config_file:
                if not isinstance(json.load(config_file), dict):
                    raise ValueError("根节点必须是 JSON 对象")
        except (OSError, UnicodeError, ValueError) as exc:
            print_error(f"Docker 配置模板无效，停止安装: {exc}")
            return False
        check_result(run_command(client, 'mkdir -p /etc/docker /data/docker-data'))
        remote_path = "/etc/docker/daemon.json"
        upload_file(client, local_path, remote_path, config=True)
        check_result(run_command(client, '/usr/bin/dockerd --validate --config-file=/etc/docker/daemon.json'))

    if not confirm_yes_no('是否配置systemd守护进程？', default=False):
        return
    for name in ('docker.service', 'docker.socket'):
        local_path = os.path.join(CONFIG_DIR, 'docker', name)
        upload_file(client, local_path, f'/etc/systemd/system/{name}', config=True)
    check_result(run_command(client, 'systemctl daemon-reload'))
    verify_unit(client, 'docker')
    print_success("systemd守护进程配置完成\n")

    if confirm_yes_no("是否配置systemd守护进程自启？", default=False):
        check_result(run_command_live(client, 'systemctl enable docker'))
        verify_enabled(client, 'docker')
        print_success("systemd守护进程自启配置完成\n")

    if confirm_yes_no("是否启动Docker服务？"):
        check_result(run_command_live(client, 'systemctl start docker'))
        verify_started(client, 'docker')
        server = check_result(run_command(client, "/usr/bin/docker -H unix:///var/run/docker.sock version --format '{{.Server.Version}}'"))[0]
        if server.strip() != stable_version:
            raise RuntimeError('Docker 服务端版本与安装计划不符')
        print_success("Docker服务启动完成\n")
    print_info("安装完成！当前docker版本：" + current_version)


def install_docker_compose(client):
    current_version = _version(client, 'docker-compose')
    if current_version != "":
        print_info("docker-compose 已安装，版本：" + current_version)
        return None
    status, stable_version = get_stable_version('https://api.github.com/repos/docker/compose/tags?page=1&per_page=5')
    if status:
        print_error(stable_version)
        return False
    if not confirm_yes_no(f'是否安装 docker-compose {stable_version}？', default=False):
        return

    url = "https://github.com/docker/compose/releases/download/v" + stable_version + "/docker-compose-linux-x86_64"
    filename = f'docker-compose-{stable_version}-linux-x86_64'
    local_path = os.path.join('packages', filename)
    remote_path = '/usr/local/src/' + filename

    downloaded = remote_download_or_upload(client, url, local_path, remote_path, manifest='checksums.txt')
    if not downloaded:
        return downloaded

    target = '/usr/local/bin/docker-compose'
    check_result(run_command_live(client, f'cp {remote_path} {target}'))
    check_result(run_command_live(client, f'chmod +x {target}'))
    current_version = _version(client, 'docker-compose', required=True)
    if current_version != stable_version:
        raise RuntimeError(f'Compose 版本不符，预期 {stable_version}，实际 {current_version}')
    print_success("docker-compose安装完成！当前docker-compose版本：" + current_version)


def manage_docker(client):
    for binary, install in (('docker', install_docker), ('docker-compose', install_docker_compose)):
        while not (version := _version(client, binary)):
            print(f'========== {binary}软件管理 ==========')
            print(f'1. 安装 {binary} 最新稳定版')
            print('0. 返回/跳过')
            if menu_choice('请选择操作编号: ', valid_choices=['1', '0'], default='0') == '0':
                return
            if install(client) is False:
                return False
        print_info(f'已安装{binary}，版本：{version}', log_output=False)

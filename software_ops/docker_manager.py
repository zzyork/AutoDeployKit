import json
import os
from utils.file_utils import CONFIG_DIR, download_file, upload_file, get_stable_version, remote_download_or_upload
from utils.output import print_info, print_error, print_warning, print_success
from utils.ssh_utils import run_command, run_command_live
from utils.choice import confirm_yes_no, menu_choice

def install_docker(client):
    print_info("docker最新稳定版为：" + stable_version)
    if confirm_yes_no("是否安装？", default=False):
        print_info("开始安装docker " + stable_version + "......\n")

        print_info("开始下载源码包并编译安装")
        url = "https://download.docker.com/linux/static/stable/x86_64/docker-" + stable_version + ".tgz"
        local_path = os.path.join("packages", "docker-" + stable_version + ".tgz")
        remote_path = "/usr/local/src/docker-" + stable_version + ".tgz"

        if not remote_download_or_upload(client, url, local_path, remote_path):
            return None
                
        cmds = [
            "tar zxf " + remote_path + " -C /usr/local/src/",
            "cp /usr/local/src/docker/* /usr/bin/",
        ]

        cmd_status = 0
        for cmd in cmds:
            output, cmd_status = run_command_live(client, cmd)
            if cmd_status != 0 :
                print_error(f"\n命令执行失败: {cmd}")
                return None

        if confirm_yes_no("是否自动配置 daemon.json 配置文件？", default=False):
            local_path = os.path.join(CONFIG_DIR, "docker", "daemon.json")
            try:
                with open(local_path, encoding="utf-8") as config_file:
                    if not isinstance(json.load(config_file), dict):
                        raise ValueError("根节点必须是 JSON 对象")
            except (OSError, UnicodeError, ValueError) as exc:
                print_error(f"Docker 配置模板无效，停止安装: {exc}")
                return None
            _, error, cmd_status = run_command(client, "mkdir -p /etc/docker /data/docker-data")
            if cmd_status != 0:
                print_error(f"创建 Docker 配置目录失败: {error}")
                return None
            remote_path = "/etc/docker/daemon.json"
            upload_file(client, local_path, remote_path)

        if confirm_yes_no("是否配置systemd守护进程？", default=False):
            local_path = os.path.join(CONFIG_DIR, "docker", "docker.service")
            remote_path = "/etc/systemd/system/docker.service"
            upload_file(client, local_path, remote_path)
            local_path = os.path.join(CONFIG_DIR, "docker", "docker.socket")
            remote_path = "/etc/systemd/system/docker.socket"
            upload_file(client, local_path, remote_path)
            _, _, cmd_status = run_command(client, "systemctl daemon-reload")
            if cmd_status == 0:
                print_success("systemd守护进程配置完成\n")
            else:
                print_error("systemd守护进程配置失败")
                return None

        if confirm_yes_no("是否配置systemd守护进程自启？"):
            _, cmd_status = run_command_live(client, "systemctl enable docker")
            if cmd_status != 0:
                print_error("Docker 服务自启配置失败")
                return None
            print_success("systemd守护进程自启配置完成\n")

        if confirm_yes_no("是否启动Docker服务？"):
            _, cmd_status = run_command_live(client, "systemctl start docker")
            if cmd_status != 0:
                print_error("Docker 服务启动失败，请查看 journalctl -u docker.service -b")
                return None
            print_success("Docker服务启动完成\n")
        current_version, _, _ = run_command(client, "docker -v")
        current_version = current_version.strip() if current_version else "未知"
        print_info("安装完成！当前docker版本：" + current_version)

    else:
        print_warning(f"返回上一级")

    return None

def install_docker_compose(client):
    current_version, _, status = run_command(client, r'docker-compose -v 2>&1 | grep -oE "[0-9]+\.[0-9]+\.[0-9]+" | head -n1')
    current_version = current_version.strip() if current_version else ""
    if current_version != "":
        print_info("docker-compose 已安装，版本：" + current_version)
        return None
    status, info = get_stable_version("https://api.github.com/repos/docker/compose/tags?page=1&per_page=5")
    if status == 0:
        stable_version = info
        print_info("docker-compose最新稳定版本为：" + stable_version)
    else:
        print_error(info)
        return
    if confirm_yes_no("是否安装？", default=False):
        print_info("开始安装docker-compose " + stable_version + "......\n")

        print_info("开始下载源码包并编译安装")
        url = "https://github.com/docker/compose/releases/download/v" + stable_version + "/docker-compose-linux-x86_64"
        local_path = os.path.join("packages", "docker-compose-linux-x86_64")
        remote_path = "/usr/local/src/docker-compose-linux-x86_64"

        if not remote_download_or_upload(client, url, local_path, remote_path):
            return None
                
        cmds = [
            "cp /usr/local/src/docker-compose-linux-x86_64 /usr/local/bin/docker-compose",
            "chmod +x /usr/local/bin/docker-compose",
        ]

        cmd_status = 0
        for cmd in cmds:
            output, cmd_status = run_command_live(client, cmd)
            if cmd_status != 0 :
                print_error(f"\n命令执行失败: {cmd}")
                print_warning("中止当前操作，返回上一级菜单\n")
                break
            else:
                current_version, _, status = run_command(client, r'docker-compose -v 2>&1 | grep -oE "[0-9]+\.[0-9]+\.[0-9]+" | head -n1')
                current_version = current_version.strip() if current_version else ""
                print_success("docker-compose安装完成！当前docker-compose版本：" + current_version)

    else:
        print_warning(f"返回上一级")

    return None

def manage_docker(client):
    global current_version, status, stable_version
    status, info = get_stable_version("https://download.docker.com/linux/static/stable/x86_64/")
    if status == 0:
        stable_version = info
        print_info("Docker最新稳定版为：" + stable_version)
    else:
        print_error(info)
        return
    while True:
        current_version, _, status = run_command(client, r'docker -v 2>&1 | grep -oE "[0-9]+\.[0-9]+\.[0-9]+" | head -n1')
        current_version = current_version.strip() if current_version else ""
        if current_version == "":
            print("========== docker软件管理 ==========")
            print("1. 安装 docker 最新稳定版")
            print("0. 返回/跳过")
            choice = menu_choice("请选择操作编号: ", valid_choices=['1', '0'], default="0")
            if choice == "1":
                install_docker(client)
            elif choice == "0":
                break
            else:
                    print("无效选项，请重新输入")
        else:
            print("已安装docker，版本：" + current_version)
            current_version, _, status = run_command(client, r'docker-compose -v 2>&1 | grep -oE "[0-9]+\.[0-9]+\.[0-9]+" | head -n1')
            current_version = current_version.strip() if current_version else ""
            if current_version == "":
                print("========== docker-compose软件管理 ==========")
                print("1. 安装 docker-compose 最新稳定版")
                print("0. 返回/跳过")
                choice = menu_choice("请选择操作编号: ", valid_choices=['1', '0'], default="0")
                if choice == "1":
                    install_docker_compose(client)
                elif choice == "0":
                    break
                else:
                    print("无效选项，请重新输入")
            else:
                print("已安装docker-compose，版本：" + current_version)
                break

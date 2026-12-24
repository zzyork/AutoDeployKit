import os
import re
from colorama import Fore
from getpass import getpass
from utils.file_utils import CONFIG_DIR, upload_file_with_vars, remote_download_or_upload
from utils.output import print_info, print_error, print_warning, print_success
from utils.ssh_utils import run_command, run_command_live
from utils.choice import confirm_yes_no, menu_choice
from utils.software_check import verify_enabled, verify_started, verify_unit


stable_version = "RELEASE.2025-04-22T22-12-26Z"


def install_minio(client):
    try:
        return _install_minio(client)
    except Exception as exc:
        print_error(f'MinIO 安装流程未完成，后续步骤已中止：{exc}', log_output=False)
        return False


def _checked(client, command):
    output, _, status = run_command(client, command)
    if status:
        raise RuntimeError(f'{command} 失败（退出码 {status}）')
    return output


def _install_minio(client):
    print_info("Minio最新稳定版为：" + stable_version)
    if confirm_yes_no("是否安装？", default=False):
        print_info("开始安装minio " + stable_version + "......\n")
        
        default_install_path = "/usr/local/minio2504"
        install_path = input(Fore.MAGENTA + f"请输入Minio安装目录 (默认: {default_install_path}): ").strip()
        if not install_path:
            install_path = default_install_path
        
        default_data_dir = "/data/minio"
        data_dir = input(Fore.MAGENTA + f"请输入Minio数据目录 (默认: {default_data_dir}): ").strip()
        if not data_dir:
            data_dir = default_data_dir
        if any(not re.fullmatch(r'(?:/[\w.+-]+)+/?', p) or '..' in p.split('/') for p in (install_path, data_dir)):
            print_error('请输入有效的绝对目录')
            return False
        _checked(client, "mkdir -- " + install_path)
        _checked(client, "mkdir -- " + install_path + "/bin")
        print_success('MinIO 程序目录已就绪：' + install_path)
        _checked(client, "mkdir -p " + data_dir)
        print_success("Minio数据目录: " + data_dir + "\n")

        print_info("创建minio用户......")
        for query, missing, create in (
            ('getent group minio', 2, 'groupadd minio'),
            ('id -u minio', 1, 'useradd -r -g minio minio -s /sbin/nologin'),
        ):
            _, _, status = run_command(client, query)
            if status == missing:
                _checked(client, create)
            elif status:
                print_error('MinIO 用户或组查询失败：' + query)
                return False
        _checked(client, "chown minio:minio " + install_path)
        _checked(client, "chown minio:minio " + data_dir)
        print_success("创建minio用户完成。\n")
        

        print_info("开始下载二进制包并安装")
        url = "https://dl.minio.org.cn/server/minio/release/linux-amd64/archive/minio.RELEASE.2025-04-22T22-12-26Z"
        local_path = os.path.join("packages", "minio.RELEASE.2025-04-22T22-12-26Z")
        remote_path = "/usr/local/src/minio.RELEASE.2025-04-22T22-12-26Z"

        # 现用镜像同版本 .sha256sum，更新版本时一并核对。
        digest = '53e2a2cb16c5366ea6fbbc479c19ddb4c6a0948273e752f740fb1fbf27bb817c'
        downloaded = remote_download_or_upload(client, url, local_path, remote_path, expected_sha256=digest)
        if not downloaded:
            return downloaded

        cmds = [
            "cp -r " + remote_path + " " + install_path + "/bin/minio",
            "chmod +x " + install_path + "/bin/minio",
        ]

        for cmd in cmds:
            output, cmd_status = run_command_live(client, cmd)
            if cmd_status != 0 :
                print_error(f"\n命令执行失败: {cmd}")
                print_warning("中止当前操作，返回上一级菜单\n")
                return False
        version = _checked(client, install_path + '/bin/minio --version')
        if stable_version not in version:
            print_error('MinIO 版本验证失败')
            return False
        _checked(client, f'ln -sT {install_path}/bin/minio /usr/local/bin/minio')
        print_success('MinIO 程序安装完成：' + stable_version)

        if confirm_yes_no("是否自动配置minio.conf配置？", default=False):
            print_info("正在配置minio.conf文件...")
            local_path = os.path.join(CONFIG_DIR, "minio", "minio.conf")
            remote_path = install_path + "/minio.conf"
            minio_username = input(Fore.MAGENTA + f"请输入Minio用户名: ").strip()
            minio_password = getpass(Fore.MAGENTA + f"请输入Minio密码: ").strip()
            variables = {'MINIO_DATA_DIR': data_dir, 'MINIO_USERNAME': minio_username, 'MINIO_PASSWORD': minio_password}
            if upload_file_with_vars(client, local_path, remote_path, variables, force=True) is False:
                print_error('配置文件上传失败：' + remote_path)
                return False
            _checked(client, "chown minio:minio " + install_path + "/minio.conf")
            print_success("minio.conf文件配置完成\n")
        else:
            print_info('已跳过 minio.conf，结束本次安装，待配置后再启用服务')
            return

        if confirm_yes_no("是否配置systemd守护进程？"):
            local_path = os.path.join(CONFIG_DIR, "minio", "minio.service")
            remote_path = "/etc/systemd/system/minio.service"
            variables = {'MINIO_INSTALL_PATH': install_path}
            if upload_file_with_vars(client, local_path, remote_path, variables, force=True) is False:
                print_error('配置文件上传失败：' + remote_path)
                return False
            if run_command_live(client, 'systemctl daemon-reload')[1]:
                print_error('MinIO 服务文件已上传，daemon-reload 失败')
                return False
            verify_unit(client, 'minio')
            print_success('systemd 守护进程配置完成')

        else:
            return
        if confirm_yes_no("是否配置systemd守护进程自启？", default=False):
            if run_command_live(client, 'systemctl enable minio')[1]:
                print_error('MinIO 开机自启配置失败')
                return False
            verify_enabled(client, 'minio')
            print_success('MinIO 开机自启配置完成')

        if confirm_yes_no("是否启动Minio服务？"):
            if run_command_live(client, 'systemctl start minio')[1]:
                print_error('MinIO 服务启动失败')
                return False
            verify_started(client, 'minio', (9000, 9001))
            print_success('Minio服务启动完成')

        state, _, status = run_command(client, 'systemctl is-active firewalld')
        if status == 3 and state.strip() == 'inactive':
            print_info('firewalld 未运行，跳过端口配置')
            return
        if status or state.strip() != 'active':
            print_error('firewalld 状态查询异常，端口配置未执行')
            return False
        if not confirm_yes_no('是否添加 9000/tcp、9001/tcp 永久放行规则？'):
            print_warning('已跳过防火墙配置')
            return
        for port in (9000, 9001):
            if run_command(client, f'firewall-cmd --permanent --add-port={port}/tcp')[2]:
                print_error(f'{port}/tcp 永久规则添加失败，后续操作及 reload 未执行')
                return False
            print_info(f'{port}/tcp 永久规则已添加，尚未重载')
        if not confirm_yes_no('是否执行 firewall-cmd --reload 加载全部永久配置？'):
            print_warning('永久规则已添加，已跳过重载')
            return
        if run_command(client, 'firewall-cmd --reload')[2]:
            print_error('两条永久规则已添加，reload 失败，运行时放行未确认')
            return False
        for port in (9000, 9001):
            if run_command(client, f'firewall-cmd --query-port={port}/tcp')[2]:
                print_error(f'防火墙已重载，{port}/tcp 运行时放行验证失败')
                return False
        print_success('已开放9000和9001端口')
    else:
        print_warning('已跳过安装')


def manage_minio(client):
    print_info("Minio最新稳定版：" + stable_version)
    while True:
        output, _, status = run_command(client, '/usr/local/bin/minio --version')
        if status == 127:
            output, _, status = run_command(client, 'minio --version')
        if status not in (0, 127) or (not status and not output.strip()):
            raise RuntimeError('无法确认 MinIO 当前版本，已中止安装')
        current_version = output.splitlines()[0] if not status and output else ''
        print("=== minio软件管理 ===")
        if current_version == "":
            print("1. 安装 minio 最新稳定版")
            print("0. 返回/跳过")
            choice = menu_choice(valid_choices=['1', '0'], default="0", prompt_message="请选择操作编号(默认0): ",)
            if choice == "1":
                if install_minio(client) is False:
                    return False
            elif choice == "0":
                break
        else:
            print_info("已安装minio，版本：" + current_version, log_output=False)
            break

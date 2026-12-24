import base64
import datetime
import hashlib
import json
import os
import re
import secrets
import shlex
import string
from getpass import getpass

from colorama import Fore

from utils.choice import confirm_yes_no, menu_choice
from utils.file_utils import remote_download_or_upload
from utils.linux_distro import get_linux_distribution
from utils.output import print_error, print_info, print_success, print_warning
from utils.ssh_utils import run_command, run_command_live
from utils.software_check import verify_enabled, verify_unit

RABBITMQ_VERSION = "4.2.0"
RABBIT_ROOT = "/usr/local/rabbitmq_server4.2"
RABBIT_UNIT = "/etc/systemd/system/rabbitmq-server.service"
RABBIT_CTL = RABBIT_ROOT + "/sbin/rabbitmqctl"
ERLANG_VERSION = "27.3.4.11"
# GitHub release asset digests; cached/team-library packages must match as well.
RABBITMQ_SHA256 = "5eaebefc8d2e3e24fe123a38769577f98d2085e56429bc5024fd437e65514c85"
ERLANG_SHA256 = {
    "7": "598514aba44f023b4e0d8bcf6803cd05b07da40901f6680354f21b63be91c76a",
    "8": "06adab0e4ba188d151b99e285aa8c291bc3b74918787e08d765189ffe46c9a8e",
    "9": "9f299130d6bcb2218dfc9a6f6d0a5bff5ba4a5ab8bad4a70e7913bc41f941c6a",
}
ERLANG_VERSION_COMMAND = (
    "erl -noshell -eval "
    + shlex.quote(
        '{ok, V} = file:read_file(filename:join([code:root_dir(), "releases", '
        'erlang:system_info(otp_release), "OTP_VERSION"])), '
        '{ok, _} = application:ensure_all_started(crypto), io:put_chars(V), halt().'
    )
)


def install_rabbitmq(client, version=None):
    # ponytail: 固定已核验的版本和校验和；需要其他版本时先核对兼容矩阵及发布资产。
    if version is not None and version != RABBITMQ_VERSION:
        print_error("当前通用二进制安装仅支持 RabbitMQ " + RABBITMQ_VERSION)
        return False
    try:
        distribution = get_linux_distribution(client)
    except (RuntimeError, ValueError) as exc:
        print_error(str(exc))
        return False
    el_version = distribution["el_series"]
    install_path = RABBIT_ROOT
    profile_path = "/etc/profile.d/rabbitmq.sh"
    service_path = RABBIT_UNIT
    installed, error, status = run_command(client, "rpm -q rabbitmq-server")
    if status == 0:
        print_info("RabbitMQ 已安装：" + installed)
        return
    if status != 1:
        print_error("无法检查 RabbitMQ RPM：" + (error or installed))
        return False
    installed, error, status = run_command(client, "command -v rabbitmqctl")
    if status == 0:
        print_info("已存在 RabbitMQ CLI，不重复安装：" + installed)
        return
    if status != 1:
        print_error("无法检查 RabbitMQ CLI：" + error)
        return False
    for path in (install_path, profile_path, service_path, "/usr/lib/systemd/system/rabbitmq-server.service"):
        _, error, status = run_command(client, "test -e " + path + " || test -L " + path)
        if status != 1:
            print_error("安装目标已存在或无法检查，不会覆盖：" + path + " " + error)
            return False
    arch, error, status = run_command(client, "uname -m")
    if status != 0 or arch != "x86_64":
        print_error("当前已核验的 Erlang RPM 仅支持 x86_64：" + (error or arch))
        return False
    _, _, status = run_command(client, "command -v dnf")
    package_manager = "dnf"
    if status != 0:
        _, _, status = run_command(client, "command -v yum")
        if status != 0:
            print_error("目标主机没有 dnf 或 yum，无法安装依赖")
            return False
        package_manager = "yum"
    erl_path, error, status = run_command(client, "command -v erl")
    if status not in (0, 1):
        print_error("无法检查 Erlang：" + error)
        return False
    install_erlang = status == 1
    if not install_erlang:
        current_erlang, error, status = run_command(client, ERLANG_VERSION_COMMAND)
        if status != 0 or not re.fullmatch(r"27(?:\.[0-9]+)+", current_erlang):
            print_error("现有 Erlang 无法运行或不是兼容的 27.x，不会自动替换：" + (error or current_erlang))
            return False
        if not re.fullmatch(r"/[A-Za-z0-9_./+-]+", erl_path):
            print_error("无法安全地将 Erlang 路径用于 systemd：" + erl_path)
            return False
    else:
        erl_path = "/usr/bin/erl"

    erlang_package = f"erlang-{ERLANG_VERSION}-1.el{el_version}.x86_64.rpm"
    rabbitmq_package = f"rabbitmq-server-generic-unix-{RABBITMQ_VERSION}.tar.xz"
    print_warning("RabbitMQ 4.2 社区支持已于 2026-07-31 结束。")
    if el_version == "7":
        print_warning("EL7 兼容系统使用官方一次性 Erlang RPM；CentOS/RHEL 7 常规支持已结束。")
    print_info(
        f"目标系统：{distribution['pretty_name']}（使用 el{el_version} Erlang RPM）。\n"
        f"将安装 RabbitMQ {RABBITMQ_VERSION} 到 {install_path}，"
        f"{'安装 Erlang ' + ERLANG_VERSION if install_erlang else '复用 Erlang ' + current_erlang}，"
        f"并写入 {profile_path}。"
    )
    if not confirm_yes_no("是否确认以上安装操作？", default=False):
        return
    for command in (f"{package_manager} -y install socat ncurses-libs wget xz", "mkdir -p /usr/local/src"):
        output, status = run_command_live(client, command)
        if status != 0:
            print_error("安装准备失败：" + (output or command))
            return False
    packages = [("rabbitmq-server", RABBITMQ_VERSION, rabbitmq_package, RABBITMQ_SHA256)]
    if install_erlang:
        packages.insert(0, ("erlang-rpm", ERLANG_VERSION, erlang_package, ERLANG_SHA256[el_version]))
    for repository, release, filename, checksum in packages:
        url = f"https://github.com/rabbitmq/{repository}/releases/download/v{release}/{filename}"
        remote_path = "/usr/local/src/" + filename
        local_path = os.path.join("packages", filename)
        downloaded = remote_download_or_upload(client, url, local_path, remote_path, expected_sha256=checksum)
        if not downloaded:
            return downloaded
        digest, error, status = run_command(client, "sha256sum " + remote_path)
        if status != 0 or not digest.split() or digest.split()[0] != checksum:
            print_error("安装包 SHA256 校验失败，不会安装或解压：" + filename + " " + error)
            return False
    if install_erlang:
        output, status = run_command_live(client, f"{package_manager} -y install /usr/local/src/" + erlang_package)
        if status != 0:
            print_error("Erlang RPM 安装失败：" + output)
            return False
        current_erlang, error, status = run_command(client, ERLANG_VERSION_COMMAND)
        if status != 0 or current_erlang != ERLANG_VERSION:
            print_error("Erlang 版本或 crypto 运行验证失败：" + (error or current_erlang))
            return False
    # Create a new directory so existing data is never replaced.
    output, status = run_command_live(
        client,
        "mkdir " + install_path + " && tar -xJf /usr/local/src/" + rabbitmq_package
        + " --strip-components=1 -C " + install_path,
    )
    if status != 0:
        print_error("RabbitMQ 解压失败：" + output)
        return False
    ctl = install_path + "/sbin/rabbitmqctl"
    installed, error, status = run_command(client, ctl + " version")
    if status != 0 or installed != RABBITMQ_VERSION:
        print_error("RabbitMQ CLI 版本验证失败：" + (error or installed))
        return False
    profile = 'export PATH="$PATH:' + install_path + '/sbin"\n'
    output, status = run_command_live(
        client, "(set -C; printf %s " + shlex.quote(profile) + " > " + profile_path + ")"
    )
    if status != 0:
        print_error("环境变量配置失败：" + output)
        return False
    print_success(f"RabbitMQ {installed} 安装完成：{install_path}；Erlang {current_erlang}")
    return _configure_rabbitmq(client, install_path, erl_path)


def _configure_rabbitmq(client, install_path, erl_path):
    if confirm_yes_no("是否启用 rabbitmq_management 管理插件（写入离线插件配置）？", default=False):
        output, status = run_command_live(
            client, install_path + "/sbin/rabbitmq-plugins --offline enable rabbitmq_management"
        )
        if status != 0:
            print_error("启用管理插件失败：" + output)
            return False
    _, _, status = run_command(client, "test -d /run/systemd/system")
    if status != 0:
        print_warning("未检测到运行中的 systemd，跳过服务配置及管理员创建")
        return
    service_path = RABBIT_UNIT
    service = (
        "[Unit]\nDescription=RabbitMQ broker\nAfter=syslog.target network.target\n\n"
        "[Service]\nType=simple\nUser=root\nGroup=root\n"
        f'Environment="PATH={os.path.dirname(erl_path)}:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"\n'
        f"WorkingDirectory={install_path}\nExecStart={install_path}/sbin/rabbitmq-server\n"
        f"ExecStop={install_path}/sbin/rabbitmqctl stop\nLimitNOFILE=65536\n\n"
        "[Install]\nWantedBy=multi-user.target\n"
    )
    print_info("拟写入 " + service_path + "，随后执行 systemctl daemon-reload：\n" + service)
    print_warning("按文档使用 root 运行服务；生产环境建议另行评估专用账号")
    if not confirm_yes_no("是否创建以上 systemd 服务并重新加载配置？", default=False):
        return
    for command in (
        "(set -C; printf %s " + shlex.quote(service) + " > " + service_path + ")",
        "systemctl daemon-reload",
    ):
        output, status = run_command_live(client, command)
        if status != 0:
            print_error("systemd 配置失败：" + output)
            return False
    verify_unit(client, 'rabbitmq-server')
    if not confirm_yes_no("是否执行 systemctl start rabbitmq-server 并设置开机自启？", default=False):
        return
    output, status = run_command_live(client, "systemctl start rabbitmq-server")
    if status != 0:
        print_error("RabbitMQ 启动失败：" + output)
        return False
    ctl = install_path + "/sbin/rabbitmqctl"
    output, error, status = run_command(client, ctl + " --timeout 60 await_startup")
    if status != 0:
        print_error("RabbitMQ 启动验证失败：" + (error or output))
        return False
    if not _rabbit_active(client):
        print_error("RabbitMQ 服务状态异常")
        return False
    output, status = run_command_live(client, install_path + '/sbin/rabbitmq-diagnostics --timeout 30 check_port_connectivity')
    if status:
        print_error('RabbitMQ 监听端口连通性验证失败')
        return False
    output, status = run_command_live(client, "systemctl enable rabbitmq-server")
    if status != 0:
        print_error("RabbitMQ 开机自启配置失败：" + output)
        return False
    verify_enabled(client, 'rabbitmq-server')
    print_success("RabbitMQ 服务已启动并设置开机自启")
    return _create_rabbitmq_admin(client, ctl)


def _create_rabbitmq_admin(client, ctl):
    users, error, status = run_command(client, ctl + " list_users --formatter=json")
    try:
        users = json.loads(users)
        if status != 0 or not isinstance(users, list) or any(
            not isinstance(user, dict) or "user" not in user for user in users
        ):
            raise ValueError("无法读取用户列表")
    except ValueError:
        print_error("无法确认现有用户，跳过管理员创建：" + error)
        return False
    if any(user["user"] == "admin" for user in users):
        print_warning("admin 已存在，不修改其密码、角色或权限")
        return
    if not confirm_yes_no("是否创建 admin 管理员并授予 / vhost 的配置、写入、读取权限？", default=False):
        return
    try:
        password = getpass("请输入随机管理员密码（至少 12 位，含大小写、数字及特殊符号）：")
        if (
            len(password) < 12
            or not all(
                any(char in group for char in password)
                for group in (string.ascii_lowercase, string.ascii_uppercase, string.digits, string.punctuation)
            )
            or any(char not in string.ascii_letters + string.digits + string.punctuation for char in password)
        ):
            print_error("密码不符合要求，未创建管理员")
            return False
        if getpass("请再次输入管理员密码：") != password:
            print_error("两次密码不一致，未创建管理员")
            return False
    except (EOFError, KeyboardInterrupt):
        print_warning("已取消管理员创建")
        return
    # Fresh generic installations use rabbit_password_hashing_sha256 by default.
    salt = secrets.token_bytes(4)
    hashed = base64.b64encode(salt + hashlib.sha256(salt + password.encode()).digest()).decode()
    _, _, status = run_command(
        client, ctl + " add_user admin " + shlex.quote(hashed) + " --pre-hashed-password"
    )
    if status != 0:
        print_error("管理员创建失败，请检查服务日志；不会输出密码或密码哈希")
        return False
    for command in (
        ctl + " set_user_tags admin administrator",
        ctl + ' set_permissions -p / admin ".*" ".*" ".*"',
    ):
        output, status = run_command_live(client, command)
        if status != 0:
            print_error("admin 已创建，但角色或权限设置失败，请人工核查：" + output)
            return False
    print_success("admin 管理员配置完成")


def upgrade_rabbitmq(client, version=None):
    # TODO：实现升级逻辑
    pass


def _rabbit_active(client):
    state, _, status = run_command(client, 'systemctl is-active rabbitmq-server.service')
    return status == 0 and state == 'active'


def _rabbit_version(client):
    version, _, status = run_command(client, RABBIT_CTL + ' version')
    return version if status == 0 and re.fullmatch(r'\d+\.\d+\.\d+', version) else ''


def _rabbit_files(client, root, unit):
    content, _, status = run_command(client, 'cat ' + unit)
    if status or f'ExecStart={RABBIT_ROOT}/sbin/rabbitmq-server' not in content.splitlines():
        return False
    return all(run_command(client, f'test -x {root}/sbin/{name}')[2] == 0
               for name in ('rabbitmq-server', 'rabbitmqctl'))


def backup_rabbitmq(client):
    version = _rabbit_version(client)
    if not version or not _rabbit_files(client, RABBIT_ROOT, RABBIT_UNIT):
        print_error('RabbitMQ 版本、程序或服务文件与项目安装布局不符')
        return False
    timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    directory = f'/data/backups/rabbitmq_backup_{version}_{timestamp}'
    commands = ['mkdir -p /data/backups', f'mkdir -m 700 {directory}',
                f'cp -a {RABBIT_UNIT} {directory}/']
    # 通用发行包的 var 可能包含实时消息数据，程序回滚不得覆盖它。
    parts = ['sbin', 'plugins']
    for part in ('etc', 'escript'):
        _, err, status = run_command(client, f'test -d {RABBIT_ROOT}/{part}')
        if status == 0:
            parts.append(part)
        elif status != 1 or err:
            print_error('检查 RabbitMQ 目录失败：' + part)
            return False
    commands.extend(f'cp -a {RABBIT_ROOT}/{part} {directory}/' for part in parts)
    data_dirs = []
    if confirm_yes_no('是否备份数据目录（可能很大，建议单独备份）？', default=False):
        for path in (RABBIT_ROOT + '/var', '/data/rabbitmq', '/var/lib/rabbitmq', '/usr/local/rabbitmq/data'):
            _, err, status = run_command(client, 'test -d ' + path)
            if status == 0:
                commands.append(f'cp -a {path} {directory}/data_{len(data_dirs)}')
                data_dirs.append(path)
            elif status != 1 or err:
                print_error('检查 RabbitMQ 数据目录失败：' + path)
                return False
    info = dict(version=version, timestamp=timestamp, backup_dir=directory,
                rabbitmq_binary=RABBIT_ROOT + '/sbin/rabbitmq-server', install_dirs=[RABBIT_ROOT],
                systemd_service=RABBIT_UNIT, parts=parts, data_dirs=data_dirs)
    for command in commands:
        if run_command(client, command)[2]:
            print_error('RabbitMQ 备份失败：' + command)
            return False
    if run_command(client, f'tee {directory}/backup_info.json', stdin_text=json.dumps(info))[2]:
        print_error('创建 RabbitMQ 备份清单失败')
        return False
    print_success('RabbitMQ 备份完成：' + directory)
    return info


def rollback_rabbitmq(client):
    """回滚rabbitmq到之前的版本"""
    print_info("查找可用的rabbitmq备份...")
    
    # 查找备份目录
    output, error, status = run_command(client, "find /data/backups -maxdepth 1 -type d -name 'rabbitmq_backup_*' 2>/dev/null | sort -r")
    if status != 0 or not output.strip():
        print_warning("未找到任何rabbitmq备份")
        return
    
    backup_dirs = _rabbit_dirs(output)
    if not backup_dirs:
        return
    print_info("找到以下备份:")
    for i, backup_dir in enumerate(backup_dirs, 1):
        # 读取备份信息
        info_file = f"{backup_dir}/backup_info.json"
        output, error, status = run_command(client, f'cat {info_file} 2>/dev/null')
        if status == 0:
            try:
                backup_info = json.loads(output)
                print(f"{i}. 版本: {backup_info['version']}, 时间: {backup_info['timestamp']}")
            except:
                print(f"{i}. {os.path.basename(backup_dir)} (信息文件损坏)")
        else:
            print(f"{i}. {os.path.basename(backup_dir)} (无信息文件)")
    
    choice = menu_choice("\n请选择要回滚到的备份编号 (0取消): ", valid_choices=[str(i) for i in range(len(backup_dirs) + 1)], default="0")
    if choice == "0":
        print_warning("取消回滚操作")
        return
    
    selected_backup = backup_dirs[int(choice) - 1]
    print_info(f"选择备份: {selected_backup}")
    
    # 读取备份信息
    info_file = f"{selected_backup}/backup_info.json"
    output, error, status = run_command(client, f'cat {info_file}')
    if status != 0:
        print_error("无法读取备份信息文件")
        return False
    
    try:
        backup_info = json.loads(output)
    except:
        print_error("备份信息文件格式错误")
        return False
    
    parts = backup_info.get('parts') if isinstance(backup_info, dict) else None
    unit = selected_backup + '/rabbitmq-server.service'
    if (parts not in (['sbin', 'plugins'], ['sbin', 'plugins', 'etc'],
                      ['sbin', 'plugins', 'escript'], ['sbin', 'plugins', 'etc', 'escript']) or
            backup_info.get('systemd_service') != RABBIT_UNIT or
            backup_info.get('install_dirs') != [RABBIT_ROOT] or
            backup_info.get('backup_dir') != selected_backup or
            not re.fullmatch(r'\d+\.\d+\.\d+', str(backup_info.get('version'))) or
            not _rabbit_files(client, selected_backup, unit) or
            any(run_command(client, f'test -d {selected_backup}/{part}')[2] for part in parts)):
        print_error('RabbitMQ 备份不完整或旧版服务路径不匹配，已中止回滚')
        return False
    commands = [f'cp -a {selected_backup}/{part}/. {RABBIT_ROOT}/{part}/' for part in parts]
    commands.extend([f'cp -aT {unit} {RABBIT_UNIT}', 'systemctl daemon-reload'])
    print_info('\n'.join(commands))
    if not confirm_yes_no(f"确认回滚 RabbitMQ 到 {backup_info['version']}？", default=False):
        return
    for command in commands:
        if run_command_live(client, command)[1]:
            print_error('RabbitMQ 回滚未完成：' + command)
            return False
    if _rabbit_version(client) != backup_info['version']:
        print_error('RabbitMQ 回滚后 CLI 版本不匹配')
        return False
    print_success('RabbitMQ 程序与服务文件已恢复')
    if confirm_yes_no('是否执行 systemctl restart rabbitmq-server.service 应用回滚？', default=False):
        if (run_command_live(client, 'systemctl restart rabbitmq-server.service')[1] or
                run_command(client, RABBIT_CTL + ' --timeout 60 await_startup')[2] or not _rabbit_active(client)):
            print_error('RabbitMQ 服务重启或验证失败')
            return False
        print_success('RabbitMQ 服务已运行')


def _rabbit_dirs(output):
    return [p for p in output.splitlines() if re.fullmatch(r'/data/backups/rabbitmq_backup_[\w.-]+', p)]


def list_rabbitmq_backups(client):
    print_info("查找rabbitmq备份...")
    
    output, error, status = run_command(client, "find /data/backups -maxdepth 1 -type d -name 'rabbitmq_backup_*' 2>/dev/null | sort -r")
    if status != 0 or not output.strip():
        print_warning("未找到任何rabbitmq备份")
        return
    
    backup_dirs = _rabbit_dirs(output)
    print_success(f"找到 {len(backup_dirs)} 个备份:")
    
    for i, backup_dir in enumerate(backup_dirs, 1):
        info_file = f"{backup_dir}/backup_info.json"
        output, error, status = run_command(client, f'cat {info_file} 2>/dev/null')
        if status == 0:
            try:
                backup_info = json.loads(output)
                print(f"{i}. 版本: {backup_info['version']}, 时间: {backup_info['timestamp']}")
                print(f"   目录: {backup_dir}")
                if backup_info.get('install_dirs'):
                    print(f"   安装目录: {', '.join(backup_info['install_dirs'])}")
                if backup_info.get('data_dirs'):
                    print(f"   数据目录: {', '.join(backup_info['data_dirs'])}")
                print()
            except:
                print(f"{i}. {os.path.basename(backup_dir)} (信息文件损坏)")
        else:
            print(f"{i}. {os.path.basename(backup_dir)} (无信息文件)")

def manage_rabbitmq(client):
    while True:
        current_version = _rabbit_version(client)
        print("========== RabbitMQ软件管理 ==========")
        if not current_version:
            print(f"1. 安装 RabbitMQ {RABBITMQ_VERSION}")
            print("2. 手动指定版本号")
            print("0. 返回/跳过")
            choice = menu_choice("请选择操作编号: ", valid_choices=['1', '2', '0'], default="0")
            if choice == "0":
                break
            version = RABBITMQ_VERSION if choice == '1' else input(Fore.MAGENTA + '请输入版本号: ').strip()
            if install_rabbitmq(client, version=version) is False:
                return False
        else:
            print_success("当前RabbitMQ版本：" + current_version)
            print_info("服务运行中" if _rabbit_active(client) else "服务未运行或状态查询失败")
            print("1. 升级 RabbitMQ 到最新LTS版本")
            print("2. 备份当前 RabbitMQ 版本")
            print("3. 回滚 RabbitMQ 到之前版本")
            print("4. 查看所有备份")
            print("0. 返回/跳过")
            choice = menu_choice("请选择操作编号: ", valid_choices=['1', '2', '3', '4', '0'], default="0")
            if choice == "1":
                upgrade_rabbitmq(client)
            elif choice == "2":
                if backup_rabbitmq(client) is False:
                    return False
            elif choice == "3":
                if rollback_rabbitmq(client) is False:
                    return False
            elif choice == "4":
                list_rabbitmq_backups(client)
            elif choice == "0":
                break
            else:
                print_warning("无效选项，请重新输入", log_output=False)

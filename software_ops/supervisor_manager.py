import os
import posixpath
import re
import shlex
from getpass import getpass
from pathlib import Path
from string import Template

from server_ops.pkg_ops import confirmed_transaction
from utils.choice import confirm_yes_no, menu_choice
from utils.file_utils import CONFIG_DIR, upload_file, upload_text
from utils.output import print_error, print_info, print_success, print_warning
from utils.server_utils import listen_query, tcp_port
from utils.software_check import check_software_started, verify_enabled, verify_started, verify_unit
from utils.ssh_utils import run_command, run_command_live, check_result, change_preview


def _valid_path(path):
    return bool(re.fullmatch(r'(?:/[A-Za-z0-9_.+-]+)+', path)) and posixpath.normpath(path) == path


def get_ini_base_dir(client):
    query = r"sed -n '/^\s*\[include\]/,/^\s*\[/s/^\s*files\s*=\s*//p' /etc/supervisord.conf"
    patterns = shlex.split(check_result(run_command(client, query))[0], comments=True)
    dirs = {posixpath.dirname(p) for p in patterns if posixpath.basename(p) == '*.ini'
            and _valid_path(posixpath.dirname(p))}
    if len(dirs) != 1:
        raise ValueError('无法唯一确定 Supervisor 的 *.ini 目录')
    directory = dirs.pop()
    if any(p not in (directory + '/*.ini', directory + '/*/*.ini') for p in patterns):
        raise ValueError('存在其他 include 路径，请先核对')
    return directory


def _version(client):
    for binary in ('/usr/local/bin/supervisord', '/usr/bin/supervisord', 'supervisord'):
        out, _, status = check_result(run_command(client, binary + ' --version'), (0, 127))
        if status == 0:
            if not re.fullmatch(r'\d+(?:\.\d+)+', out.strip()):
                raise RuntimeError('无法确认 Supervisor 版本')
            return out.strip()
    return ''


def install_supervisor(client):
    if check_result(run_command(client, 'python3 -m pip --version'), (0, 1, 127))[2]:
        if not confirmed_transaction(client, 'install', 'python3-pip'):
            return
    cmds = ['python3 -m pip install supervisor', 'mkdir -vp /var/log/supervisor',
            'mkdir -vp /var/run/supervisor']
    if confirm_yes_no(change_preview(client, '确认安装 Supervisor？', *cmds), default=False):
        for cmd in cmds:
            _, cmd_status = run_command_live(client, cmd)
            if cmd_status != 0:
                print_error(f"命令执行失败: {cmd}")
                print_warning("中止当前操作，返回上一级菜单")
                return False

        choice = 'n'
        if confirm_yes_no("是否自动配置 supervisord.conf 文件？", default=False):
            while True:
                ini_path = input("请输入ini配置文件保存路径（默认：/etc/supervisord.d）：").strip()
                if ini_path == "":
                    ini_path = "/etc/supervisord.d"
                if _valid_path(ini_path):
                    break
                print_error("请输入正确的绝对路径")

            local_path = os.path.join(CONFIG_DIR, "supervisor", "supervisord.conf")
            remote_path = "/etc/supervisord.conf"
            choice = menu_choice("是否开启web UI管理服务？(y/n): ", valid_choices=['y', 'n'], default='n')
            if not choice:
                return
            
            template = Path(local_path).read_text(encoding='utf-8')
            variables = {'INI_PATH': ini_path, 'USERNAME': '', 'PASSWORD': ''}
            if choice == 'y':
                username = input('请输入 Web UI 用户名：').strip()
                password = getpass('请输入 Web UI 密码（至少 12 位，含字母和数字）：')
                if (not re.fullmatch(r'[A-Za-z0-9_.-]+', username)
                        or not re.fullmatch(r'[A-Za-z0-9_!@.+,:=-]{12,}', password)
                        or not re.search('[a-zA-Z]', password) or not re.search('[0-9]', password)):
                    print_error('用户名或密码无效，密码仅支持字母、数字和 _!@.+,:=-')
                    return False
                if check_result(run_command(client, listen_query(9001)))[0]:
                    print_error('Web UI 端口 9001 已占用')
                    return False
                template = re.sub(r'(?m)^;(?=\[inet_http_server\]|port=127\.0\.0\.1:9001|username=\$|password=\$)', '', template)
                variables.update(USERNAME=username, PASSWORD=password)
            mkdir = f'mkdir -p -- {ini_path}'
            preview = Template(template).safe_substitute(variables, PASSWORD='<已隐藏>')
            print_info(change_preview(client, f'拟写入 {remote_path}\n{preview}', mkdir), log_output=False)
            if not confirm_yes_no('确认创建目录并部署 Supervisor 配置？', default=False):
                return
            check_result(run_command(client, mkdir))
            upload_text(client, Template(template).safe_substitute(variables), remote_path)

        unit = Path(CONFIG_DIR, 'supervisor', 'supervisord.service').read_text(encoding='utf-8')
        if confirm_yes_no(change_preview(client, f'确认配置 /etc/systemd/system/supervisord.service？\n{unit}', 'systemctl daemon-reload'), default=False):
            local_path = os.path.join(CONFIG_DIR, "supervisor", "supervisord.service")
            remote_path = "/etc/systemd/system/supervisord.service"
            upload_file(client, local_path, remote_path, config=True)
            _, _, cmd_status = run_command(client, "systemctl daemon-reload")
            if cmd_status == 0:
                verify_unit(client, 'supervisord')
                print_success("systemd守护进程配置完成\n")
            else:
                print_error("systemd守护进程配置失败")
                return False

        else:
            return
        if confirm_yes_no(change_preview(client, '确认自启？', 'systemctl enable supervisord'), False):
            check_result(run_command_live(client, "systemctl enable supervisord"))
            verify_enabled(client, 'supervisord')
            print_success("systemd守护进程自启配置完成\n")

        if confirm_yes_no(change_preview(client, '确认启动？', 'systemctl start supervisord'), False):
            output, start_status = run_command_live(client, "systemctl start supervisord")
            if start_status != 0:
                print_error(f"Supervisord启动命令失败（退出码 {start_status}）：{output or '无输出'}", log_output=False)
            print_info("正在检查Supervisord的systemd状态、主进程和日志...")
            result = check_software_started(client, service_name="supervisord", retries=3, interval=2)
            for warning in result["warnings"]:
                print_warning(warning, log_output=False)
            if start_status != 0 or not result["success"]:
                print_error(f"Supervisord启动验证未通过（已检测 {result['attempts']} 次）")
                for name, check in result["checks"].items():
                    if check["success"] is True:
                        continue
                    detail = "\n".join(text for text in (check["stdout"], check["stderr"]) if text)
                    print_info(f"{name}（退出码 {check['exit_code']}）：\n{detail or '未返回检测证据'}", log_output=False)
                print_warning("软件已安装，但启动未确认成功；请检查服务配置和日志")
                return False
            if choice == 'y':
                verify_started(client, 'supervisord', (9001,))
            print_success("Supervisord服务已通过启动状态检测\n")
            for line in result["checks"].get("logs", {}).get("error_matches", []):
                print_warning(line, log_output=False)
        else:
            print_warning("已跳过启动Supervisord服务，未执行启动状态检测")
        current_version = _version(client)
        if not current_version:
            print_error('Supervisor 安装后检测失败')
            return False
        print_info("安装完成！当前supervisor版本：" + current_version)

    else:
        print_warning(f"返回上一级菜单")
    return None

def _new_program_ports(command):
    args = shlex.split(command)
    ports = set()
    for index, arg in enumerate(args):
        option, separator, value = arg.partition('=')
        if option not in ('-Dserver.port', '--server.port', '--port'):
            continue
        if not separator:
            value = args[index + 1] if index + 1 < len(args) else ''
        ports.add(tcp_port(value))
    if not ports:
        value = input('请输入应用 TCP 监听端口，无监听输入 none，回车取消：').strip()
        if not value:
            return None
        if value.lower() != 'none':
            ports.add(tcp_port(value))
    return sorted(ports)


def _check_ports(client, ports):
    for port in ports:
        output, error, _ = check_result(run_command(client, listen_query(port)))
        if error or output.strip():
            raise ValueError(f'无法确认 TCP 端口 {port} 空闲，取消创建')


def configure_ini(client, replace=False):
    check_result(run_command(client, 'systemctl is-active supervisord'))
    check_result(run_command(client, 'supervisorctl pid'))
    ini_base_dir = get_ini_base_dir(client)
    check_result(run_command(client, f'stat -L -- {ini_base_dir}/'))
    if replace:
        output, err, list_status = run_command(
            client,
            f"find {shlex.quote(ini_base_dir)} -maxdepth 1 -type f -name '*.ini' -printf '%f\\n'",
        )
        if list_status != 0:
            print_error(f"获取 Supervisor 子应用列表失败：{err or output}", log_output=False)
            return False
        ini_names = sorted({
            filename[:-4] for filename in output.splitlines()
            if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*\.ini", filename)
        })
        if not ini_names:
            print_warning("当前配置目录没有可修改的 Supervisor 子应用")
            return
        print_info("========== Supervisor 子应用列表 ==========")
        for index, name in enumerate(ini_names, 1):
            print_info(f"{index}. {name}")
        print_info("0. 返回")
        choice = menu_choice(
            "请选择要修改的子应用编号：",
            valid_choices=[str(index) for index in range(len(ini_names) + 1)],
            default="0",
        )
        if choice == "0":
            return
        ini_name = ini_names[int(choice) - 1]
    else:
        while True:
            ini_name = input("请输入要创建的守护进程名称：").strip()
            if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", ini_name):
                break
            print_error("名称只能包含字母、数字、下划线和连字符，且不能以符号开头")

    ini_path = posixpath.join(ini_base_dir, ini_name + ".ini")
    _, _, status = check_result(run_command(client, f"test -f {shlex.quote(ini_path)}"), (0, 1))
    if replace and status != 0:
        print_error(f"ini文件 {ini_path} 不存在，请确认后重试")
        return False
    if not replace and status == 0:
        print_error(f"ini文件 {ini_path} 已存在，取消创建")
        return False

    while True:
        program_command = input("请输入要守护的程序启动命令：").strip()
        if program_command and program_command.isprintable() and ';' not in program_command:
            break
        print_error("启动命令须为单行且不含分号")

    while True:
        directory = input("请输入程序工作目录（绝对路径）：").strip()
        if _valid_path(directory):
            break
        print_error("工作目录必须是有效的绝对路径")

    while True:
        program_user = input("请输入运行用户（默认：root）：").strip() or "root"
        if re.fullmatch(r"[a-z_][a-z0-9_-]*\$?", program_user):
            break
        print_error("请输入有效的 Linux 用户名")

    while True:
        logfile = input(f"请输入日志文件路径（默认：/data/logs/{ini_name}.log）：").strip() or f"/data/logs/{ini_name}.log"
        if _valid_path(logfile):
            break
        print_error("日志文件路径必须是有效的绝对路径")

    for folder in (directory, posixpath.dirname(logfile)):
        check_result(run_command(client, f'stat -L -- {folder}/'))
    check_result(run_command(client, f'id -u {program_user}'))
    if not replace:
        ports = _new_program_ports(program_command)
        if ports is None:
            return
        _check_ports(client, ports)
        print_info('应用 TCP 监听端口：' + (', '.join(map(str, ports)) or '无'), log_output=False)
    variables = {
        'PROGRAM_NAME': ini_name,
        'PROGRAM_COMMAND': program_command,
        'PROGRAM_DIRECTORY': directory,
        'PROGRAM_USER': program_user,
        'PROGRAM_LOGFILE': logfile,
    }
    local_path = Path(CONFIG_DIR, "supervisor", "program.ini")
    template = Template(local_path.read_text(encoding='utf-8'))
    config = template.substitute(variables)
    preview = template.substitute(variables, PROGRAM_COMMAND='<启动参数已隐藏>')
    print_info(f"拟{'替换' if replace else '创建'} {ini_path}，配置预览：\n{preview}", log_output=False)
    update = f'supervisorctl update {ini_name}'
    print_info(change_preview(client, '部署配置后仅更新指定子应用', update))
    if not confirm_yes_no("确认执行以上操作？", default=False):
        return

    if replace:
        upload_text(client, config, ini_path)
    else:
        _, _, status = check_result(run_command(client, f"test -e {shlex.quote(ini_path)}"), (0, 1))
        if status == 0:
            print_error("目标文件已存在，取消创建")
            return False
        _check_ports(client, ports)

        upload_text(client, config, ini_path, plan=None)
    actual, err, read_status = run_command(client, f"cat {shlex.quote(ini_path)}", strip_output=False)
    if read_status != 0:
        print_error(f"配置回读失败：{ini_path}（退出码 {read_status}）：{err or '无错误输出'}；未执行 supervisorctl update", log_output=False)
        return False
    if actual != config:
        expected_lines = config.splitlines(keepends=True)
        actual_lines = actual.splitlines(keepends=True)
        first_diff = next(
            (i for i, (expected, found) in enumerate(zip(expected_lines, actual_lines), 1) if expected != found),
            min(len(expected_lines), len(actual_lines)) + 1,
        )
        print_error(f"配置回读内容与模板不一致：{ini_path}（首个差异在第 {first_diff} 行；本地 {len(expected_lines)} 行，远端 {len(actual_lines)} 行）；未执行 supervisorctl update")
        return False
    _, update_status = run_command_live(client, update)
    if update_status != 0:
        print_error("supervisorctl update 失败，请检查配置")
        return False
    result, err, status = run_command(client, f"supervisorctl status {shlex.quote(ini_name)}")
    fields = result.split()
    if status or len(fields) < 2 or fields[0] != ini_name or fields[1] != 'RUNNING':
        print_error(f"子应用状态异常（退出码 {status}）：{result or err}", log_output=False)
        return False
    print_success(f"ini文件 {ini_path} 已应用，子应用运行中")
    return True

def add_ini(client):
    return configure_ini(client)

def modify_ini(client):
    return configure_ini(client, replace=True)

def delete_ini(client):
    print_error('禁止删除子应用配置')
    return False


def manage_supervisor(client):
    success = True
    current_version = _version(client)
    while True:
        if current_version == "":
            print("========== supervisor软件管理 ==========")
            print("1. 安装 supervisor 最新稳定版")
            print("0. 返回/跳过")
            choice = menu_choice("请选择操作编号: ", valid_choices=['1', '0'], default="0")
            if choice == "1":
                if install_supervisor(client) is False:
                    success = False
                current_version = _version(client)
            elif choice == "0":
                break
            else:
                print_warning("无效选项，请重新输入", log_output=False)
        else:
            print_info("Supervisor已安装，当前版本：" + current_version, log_output=False)
            print("========== ini子应用配置菜单 ==========")
            print("1. 创建子应用")
            print("2. 修改子应用")
            print("0. 返回/跳过")
            choice = menu_choice("请选择操作编号: ", valid_choices=['1', '2', '0'], default="0")
            if choice == '0':
                break
            operation = {'1': add_ini, '2': modify_ini}[choice]
            if operation(client) is False:
                success = False
    return success

import os
from getpass import getpass

from colorama import Fore

from utils.file_utils import CONFIG_DIR, get_stable_version, upload_file_with_vars, remote_download_or_upload
from utils.software_check import verify_enabled, verify_started, verify_version, verify_unit
from utils.output import print_info, print_error, print_warning, print_success
from utils.ssh_utils import run_command, run_command_live, check_result
from utils.server_utils import is_valid_ip, listen_query, tcp_port
from utils.choice import confirm_yes_no


DEFAULT_EXPORTER_PORT = 9104
INSTALL_DIR = "/usr/local/mysqld-exporter"
SERVICE_NAME = "mysqld-exporter"


def install_mysqld_exporter(client):
    out, err, code = check_result(run_command(client, f"{INSTALL_DIR}/mysqld_exporter --version"), (0, 127))
    if code == 0:
        installed_output = (out or err).splitlines()[0]
        print_success("mysqld_exporter已安装。")
        print_info(f"当前版本信息: {installed_output.strip()}\n")
        print_warning("→ 已跳过安装")
        return None

    status, stable_version = get_stable_version("https://api.github.com/repos/prometheus/mysqld_exporter/tags?page=1&per_page=5")
    if status != 0:
        print_error("✗ 获取mysqld_exporter最新版本失败，无法继续安装")
        print_warning(stable_version)
        return False
    print_info("mysqld_exporter最新发行版为：" + stable_version)
    if not confirm_yes_no('是否安装？', default=False):
        return
    if check_result(run_command(client, f'test -d {INSTALL_DIR}'), (0, 1))[2] == 0:
        print_error('安装目录已存在但未检测到程序，请核对安装状态')
        return False

    archive = f'mysqld_exporter-{stable_version}.linux-amd64.tar.gz'
    local_path = os.path.join('packages', archive)
    url = f'https://github.com/prometheus/mysqld_exporter/releases/download/v{stable_version}/{archive}'
    remote_path = f'/usr/local/src/{archive}'
    if not remote_download_or_upload(client, url, local_path, remote_path, manifest='sha256sums.txt'):
        return None

    check_result(run_command_live(client, f'mkdir -m 755 -- {INSTALL_DIR}'))
    check_result(run_command_live(client, f'tar --no-same-owner --strip-components=1 -xzf {remote_path} -C {INSTALL_DIR}'))
    out, err, _ = check_result(run_command(client, f'{INSTALL_DIR}/mysqld_exporter --version'))
    verify_version(out or err, stable_version)
    print_info("\n请在需要监控的数据库创建mysqld_exporter用户并赋予权限\n示例：\nCREATE USER 'mysqld_exporter'@'%' IDENTIFIED BY '<独立强密码>' WITH MAX_USER_CONNECTIONS 3;\nGRANT PROCESS, REPLICATION CLIENT, SELECT ON *.* TO 'mysqld_exporter'@'%';\nFLUSH PRIVILEGES;\n", log_output=False)
    db_host = input(Fore.MAGENTA + "请输入数据库地址：").strip()
    while not is_valid_ip(db_host):
        print_warning("请填写正确的IP地址！")
        db_host = input(Fore.MAGENTA + "请输入数据库地址：").strip()
    print_info("数据库地址为：" + db_host)
    db_port = input(Fore.MAGENTA + "请输入数据库端口 (默认: 3306)：").strip() or str(3306)
    db_username = input(Fore.MAGENTA + "请输入刚刚创建的数据库用户：").strip()
    db_password = getpass(Fore.MAGENTA + "请输入数据库密码：").strip()
    while not db_password:
        print_warning("数据库密码不能为空！")
        db_password = getpass(Fore.MAGENTA + "请输入数据库密码：").strip()
    exporter_port = DEFAULT_EXPORTER_PORT
    while check_result(run_command(client, listen_query(exporter_port)))[0].strip():
        exporter_port = input(Fore.MAGENTA + f'端口 {exporter_port} 已被占用，请输入新的监听端口：').strip()
    print_info(f'将使用 {exporter_port} 端口进行安装')

    variables = {
        "db_host": db_host,
        "db_port": tcp_port(db_port),
        "db_username": db_username,
        "db_password": db_password,
        "EXPORTER_PORT": exporter_port,
    }
    local_path = os.path.join(CONFIG_DIR, "prometheus", "mysqld_exporter.conf")
    remote_path = INSTALL_DIR + "/mysqld_exporter.conf"
    upload_file_with_vars(client, local_path, remote_path, variables)

    local_path = os.path.join(CONFIG_DIR, "prometheus", "mysqld-exporter.service")
    remote_path = f"/etc/systemd/system/{SERVICE_NAME}.service"
    upload_file_with_vars(client, local_path, remote_path, {"EXPORTER_PORT": exporter_port})
    check_result(run_command(client, "systemctl daemon-reload"))
    verify_unit(client, SERVICE_NAME)
    if check_result(run_command(client, listen_query(exporter_port)))[0].strip():
        raise RuntimeError(f'启动前端口 {exporter_port} 已被占用')
    check_result(run_command(client, f"systemctl enable --now {SERVICE_NAME}"))

    verify_enabled(client, SERVICE_NAME)
    verify_started(client, SERVICE_NAME, (exporter_port,))
    print_success(f'mysqld-exporter 启动、自启及端口 {exporter_port} 验证通过')


def manage_mysql_exporter(client):
    try:
        return install_mysqld_exporter(client)
    except RuntimeError as exc:
        print_error(f'mysqld-exporter 安装未完成：{exc}', log_output=False)
        return False

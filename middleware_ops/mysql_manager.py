import os
import json
import datetime
import re
import shlex
from colorama import Fore
from utils.file_utils import CONFIG_DIR, download_file, upload_file, upload_file_with_vars, get_stable_version, get_eol_date, remote_download_or_upload
from utils.output import print_info, print_error, print_success, print_warning
from utils.ssh_utils import run_command, run_command_live
from utils.choice import confirm_yes_no, menu_choice

def get_mysql_server_version(client, binary=None):
    """读取本机服务端二进制版本，不依赖客户端、登录凭据或服务运行状态。"""
    candidates = [binary] if binary else ["mysqld"]
    for candidate in candidates:
        output, _, exit_code = run_command(client, f"{shlex.quote(candidate)} --version")
        match = re.search(r"(?m)^(?:[^\r\n]*/)?mysqld\s+Ver\s+(\d+\.\d+\.\d+)\b", output)
        if exit_code == 0 and match:
            return match.group(1)
    if binary:
        return ""

    # SSH 的 PATH 不一定包含 sbin 或本项目解压安装的 bin 目录。
    output, _, _ = run_command(
        client,
        "ls -d -- /usr/sbin/mysqld /usr/libexec/mysqld /usr/local/mysql*/bin/mysqld",
    )
    for path in output.splitlines():
        if path.startswith("/"):
            version = get_mysql_server_version(client, binary=path)
            if version:
                return version
    return ""

def install_mysql(client, version=None):

    if confirm_yes_no("是否确定安装？", default=False):
        default_install_path = "/usr/local/mysql" + '.'.join(version.split('.')[:2])
        install_path = input(Fore.MAGENTA + f"请输入MySQL安装目录 (默认: {default_install_path}): ").strip()
        if not install_path:
            install_path = default_install_path
        print_info("MySQL将安装到: " + install_path + "\n")
        
        default_data_dir = "/data/mysql"
        data_dir = input(Fore.MAGENTA + f"请输入MySQL数据目录 (默认: {default_data_dir}): ").strip()
        if not data_dir:
            data_dir = default_data_dir
        print_info("MySQL数据目录: " + data_dir)
        
        default_log_dir = "/var/log/mysql"
        log_dir = input(Fore.MAGENTA + f"请输入MySQL日志目录 (默认: {default_log_dir}): ").strip()
        if not log_dir:
            log_dir = default_log_dir
        print_info("MySQL日志目录: " + log_dir + "\n")
        
        print_info("开始安装Mysql " + version + "......\n")

        print_info("创建mysql用户")
        output, status = run_command_live(client, "getent group mysql || groupadd mysql")
        output, status = run_command_live(client, "id mysql &>/dev/null || useradd -r -g mysql mysql -s /sbin/nologin")
        print_success("创建mysql用户完成。\n")

        print_info("创建数据和日志目录")
        output, status = run_command_live(client, f"mkdir -p {data_dir} && chown -R mysql:mysql {data_dir}")
        output, status = run_command_live(client, f"mkdir -p {log_dir} && chown -R mysql:mysql {log_dir}")
        print_success("创建数据和日志目录完成。\n")

        print_info("开始下载源码包并安装")
        local_path = os.path.join("packages", "mysql-" + version + "-linux-glibc2.28-x86_64.tar.xz")
        url = "https://cdn.mysql.com/Downloads/MySQL-8.0/mysql-" + version + "-linux-glibc2.28-x86_64.tar.xz"
        remote_path = "/usr/local/src/mysql-" + version + "-linux-glibc2.28-x86_64.tar.xz"

        if not remote_download_or_upload(client, url, local_path, remote_path):
            return None
                
        cmds = [
            "tar xvf " + remote_path + " -C /usr/local/src/",
            "mv /usr/local/src/mysql-" + version + "-linux-glibc2.28-x86_64 " + install_path,
            "chown -R mysql:mysql " + install_path,
            "printf '\nPATH=$PATH:" + install_path + "/bin\nexport PATH\n' >> /etc/profile"
        ]

        cmd_status = 0
        for cmd in cmds:
            output, cmd_status = run_command_live(client, cmd)
            if cmd_status != 0 :
                print_error(f"\n命令执行失败: {cmd}")
                print_warning("中止当前操作，返回上一级菜单\n")
                break

        if cmd_status == 0:
            current_version = get_mysql_server_version(client, binary=install_path + "/bin/mysqld")
            if not current_version:
                print_error("无法验证已安装的 MySQL 服务端版本，中止后续配置")
                return None
            print_info("\n安装完成！\n当前 MySQL 服务端版本：" + current_version)
            
            if confirm_yes_no("是否自动配置my.cnf文件？", default=False):
                print_success("正在配置my.cnf文件...")
                local_path = os.path.join(CONFIG_DIR, "mysql", "my.cnf")
                remote_path = "/etc/my.cnf"
                upload_file_with_vars(client, local_path, remote_path, {'MYSQL_INSTALL_PATH': install_path, 'MYSQL_DATA_DIR': data_dir, 'MYSQL_LOG_DIR': log_dir})
                cmd = "chown mysql:mysql /etc/my.cnf"
                run_command_live(client, cmd)
                print_success("✓ my.cnf文件配置完成")
                print_warning("⚠ 建议首次初始化之前根据实际需求修改my.cnf文件！")
            else:
                print_warning("→ 已跳过my.cnf文件配置")

            if confirm_yes_no("是否初始化MySQL服务？", default=False):
                print_success("正在初始化MySQL服务，请稍候...")
                run_command_live(client, install_path + "/bin/mysqld --initialize --user=mysql")
                print_success("✓ MySQL服务初始化完成")
                print_info("注意: 初始化完成后会生成临时密码，请查看日志文件获取密码")
                print_info("日志位置: " + log_dir + "/error.log\n")
            else:
                print_warning("→ 已跳过MySQL服务初始化")

            if confirm_yes_no("是否配置systemd守护进程？", default=False):
                print_success("正在配置systemd守护进程...")
                local_path = os.path.join(CONFIG_DIR, "mysql", "mysqld.service")
                remote_path = "/etc/systemd/system/mysqld.service"
                upload_file_with_vars(client, local_path, remote_path, {'MYSQL_INSTALL_PATH': install_path, 'MYSQL_DATA_DIR': data_dir, 'MYSQL_LOG_DIR': log_dir})
                run_command_live(client, "systemctl daemon-reload")
                print_success("✓ systemd守护进程配置完成")
            else:
                print_warning("→ 已跳过systemd守护进程配置")

            if confirm_yes_no("是否为MySQL服务配置开机自启动？", default=False):
                print_success("正在配置开机自启动...")
                run_command_live(client, "systemctl enable mysqld")
                print_success("✓ MySQL服务开机自启动配置完成")
            else:
                print_warning("→ 已跳过开机自启动配置")

            if confirm_yes_no("是否启动MySQL服务？", default=False):
                print_success("正在启动MySQL服务...")
                _, status = run_command_live(client, "systemctl start mysqld")
                if status != 0:
                    print_error("✗ MySQL服务启动失败！")
                else:
                    print_success("✓ MySQL服务启动成功")
                    default_password, _, _ = run_command(client, "grep -a \"A temporary password is generated\" /var/log/mysql/mysqld-error.log | tail -n1 | awk '{print $NF}'")
                    print_info("请手动连接MySQL并修改初始root密码！")
                    print_info(f"默认root密码为：{default_password}")
            else:
                print_warning("→ 已跳过MySQL服务启动")

    else:
        print_warning(f"返回上一级")

    return None

def upgrade_mysql8(client, version=None):
    # TODO：实现升级逻辑
    pass
    # print_info("开始升级 Mysql 到最新发行版 " + version + "......\n")

    # # 先备份当前版本
    # print_info("升级前备份当前mysql版本...")
    # backup_info = backup_mysql(client)
    # if backup_info is None:
    #     print_warning("备份失败，是否继续升级？")
    #     if not confirm_yes_no("继续升级？", default=False):
    #         print_warning("取消升级操作")
    #         return None
    # else:
    #     print_success("备份完成，开始升级...")

    # # 获取当前MySQL安装路径
    # current_mysql_path, _, _ = run_command(client, "which mysql")
    # install_path = current_mysql_path.replace("/bin/mysql", "")
    # if not confirm_yes_no(f"当前MySQL安装路径: {install_path}\n是否继续升级？", default=False):
    #     print_warning("返回上一级菜单\n")
    #     return None

    # print_info("开始下载源码包并编译安装")
    # local_path = os.path.join("packages", "mysql-" + version + ".tar.gz")
    # url = "https://dev.mysql.com/get/Downloads/MySQL-8.0/mysql-" + version + "-linux-glibc2.28-x86_64.tar.xz"
    # remote_path = "/usr/local/src/mysql-" + version + ".tar.gz"

    # try:
    #     download_file(url, local_path)
    # except RuntimeError as e:
    #     print_error(f"下载失败，中止升级: {e}")
    #     print_warning("返回上一级菜单\n")
    #     return None
    # upload_file(client, local_path, remote_path)
    # cmds = [
    #     "tar zxf " + remote_path + " -C /usr/local/src/",
    #     "cd /usr/local/src/mysql-" + version + "&& ./configure --prefix=" + install_path + " --with-http_stub_status_module --with-http_gzip_static_module --with-http_realip_module --with-http_sub_module --with-http_ssl_module --with-http_v2_module --with-stream",
    #     "cd /usr/local/src/mysql-" + version + "&& make && make install",
    #     "ln -fs " + install_path + "/sbin/mysql /usr/bin/mysql"
    # ]

    # cmd_status = 0
    # for cmd in cmds:
    #     output, cmd_status = run_command_live(client, cmd)
    #     if cmd_status != 0 :
    #         print_error(f"\n命令执行失败: {cmd}")
    #         print_warning("升级失败，是否回滚到之前版本？")
    #         if confirm_yes_no("是否回滚？", default=False) and backup_info:
    #             rollback_mysql(client)
    #         else:
    #             print_warning("中止当前操作，返回上一级菜单\n")
    #         break

    # if cmd_status == 0:
    #     current_version = get_mysql_server_version(client)
    #     print_success(f"\n升级已完成！\n当前mysql版本: {current_version}")
    #     print_info("建议在非业务高峰期手动重启mysql")
        
    #     # 询问是否立即重启
    #     if confirm_yes_no("是否立即重启mysql？", default=False):
    #         print_info("重启mysql服务...")
    #         output, status = run_command_live(client, 'systemctl restart mysqld')
    #         if status == 0:
    #             print_success("mysql服务重启成功")
    #         else:
    #             print_error("mysql服务重启失败，请检查配置")
    #             print_warning("如果需要，可以使用回滚功能恢复到之前版本")

_BACKUP_ROOT = '/data/backups'
_MYSQL_CONFIG = {'my.cnf': '/etc/my.cnf', 'mysqld.service': '/etc/systemd/system/mysqld.service'}
_COPY = 'cp -T --preserve=mode,ownership,timestamps'


def _checked(client, command, **kwargs):
    out, err, status = run_command(client, command, **kwargs)
    if status != 0 or err or not isinstance(out, str):
        raise ValueError(f'命令失败或返回异常 {command}')
    return out.strip()


def _layout(client, config):
    text = _checked(client, f"cat {config['my.cnf']}")
    if re.search(r'(?m)^\s*!include', text):
        raise ValueError('存在外部配置，无法确认完整的 MySQL 目录布局')
    paths = []
    for key in ('basedir', 'datadir'):
        values = re.findall(rf'(?im)^\s*{key}\s*=\s*(.*)$', text)
        if len(values) != 1 or not re.fullmatch(r'(?:/[\w.+-]+)+', values[0]):
            raise ValueError(f'无法确认 {key}')
        path = values[0]
        if _checked(client, f'readlink -e {path}') != path:
            raise ValueError(f'{key} 路径异常')
        paths.append(path)
    base, data = paths
    programs = {name: f'{base}/bin/{name}' for name in ('mysqld', 'mysql')}
    unit = _checked(client, f"cat {config['mysqld.service']}")
    starts = re.findall(r'(?m)^\s*ExecStart\s*=\s*(.*)$', unit)
    if starts != [f"{programs['mysqld']} --defaults-file=/etc/my.cnf --user=mysql"]:
        raise ValueError('服务启动路径与项目配置不一致')
    for path in (*programs.values(), *_MYSQL_CONFIG.values(), _BACKUP_ROOT):
        if path == data or path.startswith(data + '/'):
            raise ValueError('文件或备份路径位于数据库数据目录内')
    if data.startswith(_BACKUP_ROOT + '/') or _checked(client, f'realpath -m {_BACKUP_ROOT}') != _BACKUP_ROOT:
        raise ValueError('备份根目录与数据目录冲突或包含符号链接')
    return programs, data


def _fingerprints(client, files):
    result = {}
    for name, path in files.items():
        if _checked(client, f'readlink -e {path}') != path:
            raise ValueError(f'文件缺失或路径重定向 {path}')
        _checked(client, f'test -f {path}')
        _checked(client, f'test -s {path}')
        if name in ('mysqld', 'mysql'):
            _checked(client, f'test -x {path}')
        attrs = _checked(client, f"stat -c '%h %u %g %a' {path}")
        digest = _checked(client, f'sha256sum {path}').split()
        if (not re.fullmatch(r'1 [0-9]+ [0-9]+ [0-7]{3}', attrs) or len(digest) != 2 or
                digest[1] != path or not re.fullmatch('[a-f0-9]{64}', digest[0])):
            raise ValueError(f'文件链接数、权限或摘要异常 {path}')
        result[name] = [attrs, digest[0]]
    return result


def _verify_mysql(client, directory, programs, data):
    info = json.loads(_checked(client, f'cat {directory}/backup_info.json'))
    if (not isinstance(info, dict) or info.get('format') != 2 or info.get('database_included') is not False
            or 'data_dirs' in info or info.get('programs') != programs or info.get('config') != _MYSQL_CONFIG
            or info.get('backup_dir') != directory or not re.fullmatch(r'\d+\.\d+\.\d+', info.get('version', ''))
            or directory != f"{_BACKUP_ROOT}/mysql_backup_{info['version']}_{info.get('timestamp')}"):
        raise ValueError('旧备份、清单异常或安装布局不同，禁止自动恢复')
    copies = {name: f'{directory}/{name}' for name in programs | _MYSQL_CONFIG}
    if _fingerprints(client, copies) != info.get('fingerprints') or _layout(client, copies) != (programs, data):
        raise ValueError('备份文件损坏或数据库路径不匹配')
    return info


def backup_mysql(client):
    try:
        programs, data = _layout(client, _MYSQL_CONFIG)
        files = programs | _MYSQL_CONFIG
        fingerprints = _fingerprints(client, files)
        version = get_mysql_server_version(client, binary=programs['mysqld'])
        if not version:
            raise ValueError('无法获取 MySQL 服务端版本')
        stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        directory = f'{_BACKUP_ROOT}/mysql_backup_{version}_{stamp}'
        info = dict(format=2, database_included=False, programs=programs, config=_MYSQL_CONFIG,
                    version=version, backup_dir=directory, timestamp=stamp, fingerprints=fingerprints)
        commands = [f'mkdir -p {_BACKUP_ROOT}', f'mkdir -m 700 {directory}']
        commands.extend(f'{_COPY} {path} {directory}/{name}' for name, path in files.items())
        manifest = f'tee {directory}/backup_info.json'
        print_info('\n'.join([*commands, manifest, json.dumps(info, indent=2)]))
        if not confirm_yes_no('仅备份 MySQL 程序和配置，不含数据库数据，确认执行？', default=False):
            return
        if _layout(client, _MYSQL_CONFIG) != (programs, data):
            raise ValueError('目录布局已变化')
        for cmd in commands:
            _checked(client, cmd)
        copies = {name: f'{directory}/{name}' for name in files}
        if _fingerprints(client, copies) != fingerprints:
            raise ValueError('备份副本校验失败')
        _checked(client, manifest, stdin_text=json.dumps(info) + '\n')
        if _verify_mysql(client, directory, programs, data) != info:
            raise ValueError('备份清单回读异常')
        print_info(f'MySQL 程序和配置已备份至 {directory}，不含数据库数据')
        return info
    except Exception as exc:
        print_error(f'MySQL 备份失败 {exc}')


def list_mysql_backups(client):
    try:
        out = _checked(client, f"find {_BACKUP_ROOT} -maxdepth 1 -type d -name 'mysql_backup_*'")
        dirs = sorted((path for path in out.splitlines() if re.fullmatch(
            r'/data/backups/mysql_backup_[\w.-]+', path)), reverse=True)
        print_info('仅支持新版程序或配置恢复，数据库数据需单独备份和恢复')
        for i, directory in enumerate(dirs, 1):
            print_info(f'{i}. {directory}（选择后校验）')
        if not dirs:
            print_warning('未找到 MySQL 备份')
        return dirs
    except Exception as exc:
        print_error(f'读取 MySQL 备份失败 {exc}')
        return []


def _require_offline(client):
    state = _checked(client, 'systemctl show -p ActiveState --value mysqld.service')
    if state != 'inactive':
        raise ValueError('仅支持在 mysqld.service 已停止时恢复文件')
    out, err, status = run_command(client, 'pgrep -x mysqld')
    if status != 1 or out or err:
        raise ValueError('存在 mysqld 进程或无法确认进程状态')


def _restore_mysql(client, info, files):
    for name, path in files.items():
        _checked(client, f"{_COPY} {info['backup_dir']}/{name} {path}")
    if _fingerprints(client, files) != {name: info['fingerprints'][name] for name in files}:
        raise ValueError('恢复文件校验失败')
    if 'mysqld' in files and get_mysql_server_version(client, files['mysqld']) != info['version']:
        raise ValueError('恢复后服务端版本不匹配')


def rollback_mysql(client):
    dirs = list_mysql_backups(client)
    if not dirs:
        return
    choice = menu_choice('选择备份编号（0 取消）', valid_choices=[str(i) for i in range(len(dirs) + 1)], default='0')
    if choice == '0':
        return
    scope = menu_choice('1 恢复程序，2 恢复配置，0 取消', valid_choices=['1', '2', '0'], default='0')
    if scope == '0':
        return
    try:
        programs, data = _layout(client, _MYSQL_CONFIG)
        target = _verify_mysql(client, dirs[int(choice) - 1], programs, data)
        files = programs if scope == '1' else _MYSQL_CONFIG
        _require_offline(client)
        if _fingerprints(client, files) == {name: target['fingerprints'][name] for name in files}:
            print_info('所选文件与备份相同，跳过恢复')
            return
        print_warning('先备份当前文件，供中途失败时恢复')
        original = backup_mysql(client)
        if not original:
            return
        for label, info in [('恢复', target), ('失败后还原', original)]:
            print_info(f"{label} MySQL {info['version']}")
            for name, path in files.items():
                print_info(f"{_COPY} {info['backup_dir']}/{name} {path}")
        if not confirm_yes_no('仅覆盖所选文件，数据库数据需独立备份。确认已检查版本兼容性并执行？', default=False):
            return
        for info in (target, original):
            if _verify_mysql(client, info['backup_dir'], programs, data) != info:
                raise ValueError('备份已变化')
        if _layout(client, _MYSQL_CONFIG) != (programs, data) or _fingerprints(client, programs | _MYSQL_CONFIG) != original['fingerprints']:
            raise ValueError('当前安装或配置已变化')
        _require_offline(client)
        try:
            _restore_mysql(client, target, files)
        except (Exception, KeyboardInterrupt) as exc:
            print_error(f"恢复失败 {exc}，尝试还原 {original['backup_dir']}")
            _require_offline(client)
            _restore_mysql(client, original, files)
            print_warning('已还原操作前的文件')
            return
        print_success('所选文件已恢复并校验。服务仍需人工核查版本、依赖和配置后启动。')
    except (Exception, KeyboardInterrupt) as exc:
        print_error(f'MySQL 文件恢复未完成，请检查当前文件和备份 {exc}')


def manage_mysql(client):
    lts_version = ""
    version_status, info = get_stable_version(
        "https://docs.oracle.com/cd/E17952_01/mysql-8.0-relnotes-en/index.html", "8.0."
    )
    if version_status == 0:
        lts_version = info
        print_info("MySQL 8.0 最新版本为：" + lts_version)
    else:
        print_error(info)
        print_warning("未能自动获取 MySQL 8.0 最新版本，请手动指定要安装的版本号")
    while True:
        current_version = get_mysql_server_version(client)
        print("\n========== Mysql软件管理 ==========")
        if not current_version:
            if lts_version:
                print("1. 安装 MySQL 8.0 最新版本")
            print("2. 指定 MySQL 8.0 版本安装")
            print("0. 返回/跳过")
            valid_choices = ['1', '2', '0'] if lts_version else ['2', '0']
            choice = menu_choice("请选择操作编号: ", valid_choices=valid_choices, default="2" if not lts_version else "0")
            if choice == "1":
                install_mysql(client, version=lts_version)
            elif choice == "2":
                while True:
                    input_version = input(Fore.MAGENTA + "请输入完整 MySQL 8.0 版本号 (例如 8.0.46): ").strip()
                    if re.fullmatch(r"8\.0\.\d+", input_version):
                        version = input_version
                        break
                    print_error("请输入完整的 MySQL 8.0 版本号，例如 8.0.46")
                eol = get_eol_date("mysql", version)
                if eol != "Unknown":
                    print_warning(f"注意: {eol}")
                install_mysql(client, version=version)
            elif choice == "0":
                break
            else:
                print("无效选项，请重新输入")
        else:
            print_success("当前 MySQL 服务端版本：" + current_version)
            if lts_version:
                print_info("MySQL 8.0 最新版本为：" + lts_version)
                print("1. 升级 MySQL 到最新 8.0 版本")
            print("2. 备份 MySQL 程序和配置（数据库数据需独立备份）")
            print("3. 离线恢复 MySQL 程序或配置文件")
            print("4. 查看所有备份")
            print("0. 返回/跳过")
            valid_choices = ['1', '2', '3', '4', '0'] if lts_version else ['2', '3', '4', '0']
            choice = menu_choice("请选择操作编号: ", valid_choices=valid_choices, default="0")
            if choice == "1":
                upgrade_mysql8(client)
            elif choice == "2":
                backup_mysql(client)
            elif choice == "3":
                rollback_mysql(client)
            elif choice == "4":
                list_mysql_backups(client)
            elif choice == "0":
                break
            else:
                print("无效选项，请重新输入")

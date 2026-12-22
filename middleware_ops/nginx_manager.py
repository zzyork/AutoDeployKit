import os
import hashlib
import re
import json
import datetime
import shlex
import posixpath
from colorama import Fore
from utils.file_utils import CONFIG_DIR, upload_file_with_vars, get_stable_version, get_eol_date, remote_download_or_upload
from utils.output import print_info, print_error, print_success, print_warning
from utils.ssh_utils import run_command, run_command_live
from utils.choice import confirm_yes_no, menu_choice


NGINX_VERSION_CMD = r'nginx -v 2>&1 | grep -oE "[0-9]+\.[0-9]+\.[0-9]+" | head -n1'


def _validate_nginx_version(version):
    if not version:
        raise ValueError("Nginx版本号不能为空")
    if not all(part.isdigit() for part in version.split('.')) or len(version.split('.')) < 2:
        raise ValueError(f"Nginx版本号格式不正确: {version}")


def _get_current_nginx_binary(client):
    output, _, status = run_command(client, 'readlink -f /usr/bin/nginx')
    return output.strip() if status == 0 and output.strip() else ""


def _get_nginx_prefix(client, nginx_binary):
    if nginx_binary:
        output, _, status = run_command(
            client,
            f'{shlex.quote(str(nginx_binary))} -V 2>&1 | tr " " "\\n" | grep -m1 "^--prefix=" | cut -d= -f2-'
        )
        if status == 0 and output.strip():
            return output.strip()
        normalized_binary = str(nginx_binary.rstrip('/')).strip().replace('\\', '/')
        return posixpath.dirname(posixpath.dirname(normalized_binary))
    return ""


def _get_systemd_service_conf(client):
    output, _, status = run_command(
        client,
        "systemctl cat nginx 2>/dev/null | grep -E '^[[:space:]]*ExecStart=' | head -n1 | grep -oE -- '-c[[:space:]]+[^[:space:]]+' | awk '{print $2}'"
    )
    return output.strip() if status == 0 and output.strip() else ""


def _get_nginx_conf_path(client, nginx_binary, nginx_prefix):
    conf_path = _get_systemd_service_conf(client)
    if conf_path:
        return conf_path

    if nginx_binary:
        output, _, status = run_command(
            client,
            f'{shlex.quote(str(nginx_binary))} -V 2>&1 | tr " " "\\n" | grep -m1 "^--conf-path=" | cut -d= -f2-'
        )
        if status == 0 and output.strip():
            return output.strip()

    return posixpath.join(str(nginx_prefix).strip().replace('\\', '/'), "conf", "nginx.conf") if nginx_prefix else ""


def _get_nginx_configure_args(client, nginx_binary, new_install_path):
    if not nginx_binary:
        return ""

    output, _, status = run_command(client, f'{shlex.quote(str(nginx_binary))} -V 2>&1')
    if status != 0 or "configure arguments:" not in output:
        return ""

    args = output.split("configure arguments:", 1)[1].strip()
    if not args:
        return ""

    parts = shlex.split(args)
    filtered = [part for part in parts if not part.startswith("--prefix=")]
    return " ".join([f"--prefix={shlex.quote(str(new_install_path))}", *(shlex.quote(str(part)) for part in filtered)])


def _copy_nginx_conf_dir(client, old_prefix, new_install_path):
    if not old_prefix or old_prefix == new_install_path:
        return True
    old_conf_dir = posixpath.join(str(old_prefix).strip().replace('\\', '/'), "conf")
    new_conf_dir = posixpath.join(str(new_install_path).strip().replace('\\', '/'), "conf")
    output, _, status = run_command(client, f'test -d {shlex.quote(str(old_conf_dir))}')
    if status != 0:
        print_warning(f"未找到旧配置目录，跳过配置目录迁移: {old_conf_dir}")
        return True

    print_info(f"迁移旧配置目录到新安装目录: {old_conf_dir} -> {new_conf_dir}")
    _, status = run_command_live(client, f'cp -a {shlex.quote(str(old_conf_dir))}/. {shlex.quote(str(new_conf_dir))}/')
    if status != 0:
        print_error("迁移nginx配置目录失败")
        return False
    return True

def install_nginx(client, version=None):

    try:
        _validate_nginx_version(version)
    except ValueError as e:
        print_error(str(e))
        return None

    if confirm_yes_no("是否确定安装？", default=False):
        # 提示输入Nginx安装目录
        default_install_path = "/usr/local/nginx" + '.'.join(version.split('.')[:2])
        install_path = input(Fore.MAGENTA + f"请输入Nginx安装目录 (默认: {default_install_path}): ").strip()
        if not install_path:
            install_path = default_install_path
        install_path = str(install_path).strip().replace('\\', '/')
        print_info("Nginx将安装到: " + install_path)
        
        # 提示输入日志目录
        default_log_dir = "/data/logs/nginx"
        log_dir = input(Fore.MAGENTA + f"请输入Nginx日志目录 (默认: {default_log_dir}): ").strip()
        if not log_dir:
            log_dir = default_log_dir
        log_dir = str(log_dir).strip().replace('\\', '/')
        print_info("Nginx日志目录: " + log_dir + "\n")
        
        print_info("开始安装Nginx " + version + "......\n")

        print_info("创建nginx用户")
        _, status = run_command_live(client, "getent group nginx || groupadd nginx")
        if status != 0:
            print_error("创建nginx用户组失败")
            return None
        _, status = run_command_live(client, "id nginx &>/dev/null || useradd -r -m -d /home/nginx -g nginx nginx")
        if status != 0:
            print_error("创建nginx用户失败")
            return None
        passwd_entry, _, status = run_command(client, "getent passwd nginx")
        fields = passwd_entry.strip().split(":")
        if status != 0 or len(fields) < 7 or not posixpath.isabs(fields[5]) or fields[5] == "/":
            print_error("无法确定nginx用户的home目录")
            return None
        home_dir = shlex.quote(fields[5])
        _, status = run_command_live(
            client, f"test -d {home_dir} || install -d -m 0750 -o nginx -g nginx {home_dir}"
        )
        if status != 0:
            print_error("创建nginx用户home目录失败")
            return None
        print_success("创建nginx用户完成。\n")

        print_info("安装依赖")
        run_command_live(client, 'dnf -y install make zlib zlib-devel gcc-c++ libtool pcre2-devel openssl-devel')
        print_success("perl安装完成。\n")

        print_info("开始下载源码包并编译安装")
        local_path = os.path.join("packages", "nginx-" + version + ".tar.gz")
        url = "https://nginx.org/download/nginx-" + version + ".tar.gz"
        remote_path = "/usr/local/src/nginx-" + version + ".tar.gz"

        if not remote_download_or_upload(client, url, local_path, remote_path):
            return None
        cmds = [
            "tar zxf " + remote_path + " -C /usr/local/src/",
            "cd /usr/local/src/nginx-" + version + " && ./configure --prefix=" + shlex.quote(str(install_path)) + " --with-http_stub_status_module --with-http_gzip_static_module --with-http_realip_module --with-http_sub_module --with-http_ssl_module --with-http_v2_module --with-stream",
            "cd /usr/local/src/nginx-" + version + " && make && make install",
            "ln -fs " + shlex.quote(str(posixpath.join(str(install_path).strip().replace('\\', '/'), "sbin", "nginx"))) + " /usr/bin/nginx",
            "mkdir -p " + shlex.quote(str(posixpath.join(str(install_path).strip().replace('\\', '/'), "conf", "conf.d"))),
        ]

        cmd_status = 0
        for cmd in cmds:
            output, cmd_status = run_command_live(client, cmd)
            if cmd_status != 0 :
                print_error(f"命令执行失败: {cmd}")
                print_warning("中止当前操作，返回上一级菜单\n")
                break

        if cmd_status == 0:
            current_version,_, _ = run_command(client, NGINX_VERSION_CMD)
            current_version = current_version.strip() if current_version else ""
            print_info("安装完成！当前nginx版本：" + current_version)
            if confirm_yes_no("是否自动调整nginx.conf文件？", default=False):
                local_path = os.path.join(CONFIG_DIR, "nginx", "nginx.conf")
                remote_path = posixpath.join(str(install_path).strip().replace('\\', '/'), "conf", "nginx.conf")
                upload_file_with_vars(client, local_path, remote_path, {'NGINX_INSTALL_PATH': install_path, 'NGINX_LOG_DIR': log_dir})
                print_success("✓ nginx.conf配置完成\n")
            if confirm_yes_no("\n是否配置systemd守护进程？", default=False):
                local_path = os.path.join(CONFIG_DIR, "nginx", "nginx.service")
                remote_path = "/etc/systemd/system/nginx.service"
                upload_file_with_vars(client, local_path, remote_path, {'install_path': install_path})
                
                # 执行systemd相关命令
                systemd_cmds = [
                    "systemctl daemon-reload",
                    f"mkdir -p {shlex.quote(str(log_dir))}",
                    "systemctl enable --now nginx",
                ]
                for cmd in systemd_cmds:
                    _, cmd_status = run_command_live(client, cmd)
                    if cmd_status != 0:
                        print_error(f"命令执行失败: {cmd}")
                        break
                else:
                    print_success("✓ systemd守护进程配置完成\n")

    else:
        print_warning(f"返回上一级")

    return None

def upgrade_nginx(client, version=None):
    try:
        _validate_nginx_version(version)
    except ValueError as e:
        print_error(str(e))
        return None

    print_warning("自动化升级Nginx存在风险：可能出现配置不兼容、编译失败、软链接切换异常、服务重启失败或业务中断。")
    print_warning("升级流程会先执行备份，但备份不等于零风险；请确认已了解影响并选择合适维护窗口。")
    if not confirm_yes_no("确认继续升级Nginx？", default=False):
        print_warning("取消升级操作")
        return None

    print_info("开始升级 Nginx 到最新发行版 " + version + "......\n")

    current_binary = _get_current_nginx_binary(client)
    current_prefix = _get_nginx_prefix(client, current_binary)
    current_conf = _get_nginx_conf_path(client, current_binary, current_prefix)

    # 先备份当前版本
    print_info("升级前备份当前nginx版本...")
    backup_info = backup_nginx(client)
    if backup_info is None:
        print_warning("备份失败，是否继续升级？")
        if not confirm_yes_no("继续升级？", default=False):
            print_warning("取消升级操作")
            return None
    else:
        print_success("备份完成，开始升级...")

    print_info("开始下载源码包并编译安装")
    local_path = os.path.join("packages", "nginx-" + version + ".tar.gz")
    url = "https://nginx.org/download/nginx-" + version + ".tar.gz"
    remote_path = "/usr/local/src/nginx-" + version + ".tar.gz"
    install_path = "/usr/local/nginx" + '.'.join(version.split('.')[:2])

    if not remote_download_or_upload(client, url, local_path, remote_path, failure_message="本地上传也失败，中止升级"):
        return None
    
    configure_args = _get_nginx_configure_args(client, current_binary, install_path)
    if not configure_args:
        print_warning("无法读取旧版nginx编译参数，将使用默认编译参数")
        configure_args = " ".join([
            f"--prefix={shlex.quote(str(install_path))}",
            "--with-http_stub_status_module",
            "--with-http_gzip_static_module",
            "--with-http_realip_module",
            "--with-http_sub_module",
            "--with-http_ssl_module",
            "--with-http_v2_module",
            "--with-stream",
        ])

    source_dir = f"/usr/local/src/nginx-{version}"
    cmds = [
        f"tar zxf {shlex.quote(str(remote_path))} -C /usr/local/src/",
        f"cd {shlex.quote(str(source_dir))} && ./configure {configure_args}",
        f"cd {shlex.quote(str(source_dir))} && make && make install",
    ]

    cmd_status = 0
    for cmd in cmds:
        output, cmd_status = run_command_live(client, cmd)
        if cmd_status != 0 :
            print_error(f"\n命令执行失败: {cmd}")
            print_warning("升级失败，是否回滚到之前版本？")
            if confirm_yes_no("是否回滚？", default=False) and backup_info:
                rollback_nginx(client)
            else:
                print_warning("中止当前操作，返回上一级菜单\n")
            break

    if cmd_status == 0:
        if not _copy_nginx_conf_dir(client, current_prefix, install_path):
            return None

        new_binary = posixpath.join(str(install_path).strip().replace('\\', '/'), "sbin", "nginx")
        test_conf = current_conf or posixpath.join(str(install_path).strip().replace('\\', '/'), "conf", "nginx.conf")
        print_info("使用新版本nginx测试当前配置...")
        _, test_status = run_command_live(client, f'{shlex.quote(str(new_binary))} -t -c {shlex.quote(str(test_conf))}')
        if test_status != 0:
            print_error("新版本nginx配置测试失败，未切换/usr/bin/nginx")
            print_warning("请检查配置兼容性；如需恢复，可使用回滚功能")
            return None

        output, link_status = run_command_live(client, f'ln -fs {shlex.quote(str(new_binary))} /usr/bin/nginx')
        if link_status != 0:
            print_error("更新/usr/bin/nginx软链接失败")
            return None

        if os.path.exists(os.path.join(CONFIG_DIR, "nginx", "nginx.service")):
            print_info("更新systemd服务文件以指向新安装目录...")
            local_service_path = os.path.join(CONFIG_DIR, "nginx", "nginx.service")
            remote_service_path = "/etc/systemd/system/nginx.service"
            upload_file_with_vars(client, local_service_path, remote_service_path, {'install_path': install_path})
            _, reload_status = run_command_live(client, 'systemctl daemon-reload')
            if reload_status != 0:
                print_error("systemd daemon-reload失败，请手动检查nginx.service")
                return None

        current_version, _, status = run_command(client, NGINX_VERSION_CMD)
        current_version = current_version.strip() if status == 0 and current_version else ""
        print_success(f"\n升级已完成！\n当前nginx版本: {current_version}")
        print_info("建议在非业务高峰期手动重启nginx")
        
        # 询问是否立即重启
        if confirm_yes_no("是否立即重启nginx？", default=False):
            print_info("重启nginx服务...")
            output, status = run_command_live(client, 'systemctl restart nginx')
            if status == 0:
                print_success("nginx服务重启成功")
                current_version, _, version_status = run_command(client, NGINX_VERSION_CMD)
                current_version = current_version.strip() if version_status == 0 and current_version else ""
                if version_status == 0 and current_version:
                    print_success("重启后当前Nginx版本：" + current_version)
                else:
                    print_warning("重启后未能获取Nginx当前版本，请手动检查")
            else:
                print_error("nginx服务重启失败，请检查配置")
                print_warning("如果需要，可以使用回滚功能恢复到之前版本")

def _config_name(path):
    return 'conf_' + hashlib.sha256(path.encode()).hexdigest()


def _config_copies(info):
    paths = info.get('config_files')
    if not isinstance(paths, list) or any(
        not isinstance(path, str) or not path.startswith('/usr/local/') or
        posixpath.normpath(path) != path or posixpath.basename(path) != 'nginx.conf'
        for path in paths
    ) or len(set(paths)) != len(paths):
        raise ValueError('Nginx 配置路径清单异常')
    if 'config_copies' not in info:
        if len(paths) <= 1:
            return {path: 'conf_nginx.conf' for path in paths}
        # 旧版平铺的配置可能已覆盖，只使用同时保存的完整安装目录。
        roots = info.get('install_dirs', [])
        if not all(any(path.startswith(root + '/') for root in roots) for path in paths):
            raise ValueError('旧备份同名配置可能已覆盖，无法确定归属，请人工核查')
        return {path: path.removeprefix('/usr/local/') for path in paths}
    copies = {path: _config_name(path) for path in paths}
    if info['config_copies'] != copies:
        raise ValueError('Nginx 配置备份映射不完整')
    return copies


def backup_nginx(client):
    """备份当前nginx安装，用于回滚"""
    print_info("开始备份当前nginx安装...")
    nginx_binary = ""
    install_dirs = []
    config_copies = {}
    systemd_service = None
    
    # 获取当前版本信息
    output, error, status = run_command(client, NGINX_VERSION_CMD)
    if status != 0:
        print_error("无法获取当前nginx版本信息")
        return None
    
    current_version = output.strip() if output else ""
    if not re.fullmatch(r'\d+\.\d+\.\d+', current_version):
        print_error('Nginx 版本异常')
        return None
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_dir = f"/data/backups/nginx_backup_{current_version}_{timestamp}"
    
    print_info(f"创建备份目录: {backup_dir}")
    
    # 创建备份目录
    if run_command(client, 'mkdir -p /data/backups')[2]:
        print_error('创建备份根目录失败')
        return None
    output, error, status = run_command(client, f'mkdir -m 700 {backup_dir}')
    if status != 0:
        print_error(f"创建备份目录失败: {backup_dir}")
        return None
    
    # 备份nginx二进制文件
    print_info("备份nginx二进制文件...")
    output, error, status = run_command(client, 'readlink -f /usr/bin/nginx')
    if status == 0:
        nginx_binary = output.strip()
        output, error, status = run_command(client, f'cp -a {shlex.quote(str(nginx_binary))} {shlex.quote(str(backup_dir))}/nginx')
        if status != 0:
            print_error("备份nginx二进制文件失败")
            return None
    else:
        print_error("无法找到nginx二进制文件路径")
        return None
    
    # 备份nginx安装目录
    print_info("备份nginx安装目录...")
    output, error, status = run_command(client, 'find /usr/local -maxdepth 1 -name "nginx*" -type d')
    if status:
        print_error('查找 Nginx 安装目录失败')
        return None
    if output.strip():
        install_dirs = [item.strip() for item in output.strip().split('\n') if item.strip()]
        if run_command(client, f'mkdir {backup_dir}/installs')[2]:
            print_error('创建 Nginx 安装目录备份区失败')
            return None
        for install_dir in install_dirs:
            dir_name = posixpath.basename(str(install_dir).strip().replace('\\', '/'))
            output, error, status = run_command(client, f'cp -a {shlex.quote(str(install_dir))} {shlex.quote(str(backup_dir))}/installs/{shlex.quote(str(dir_name))}')
            if status != 0:
                print_error(f"备份安装目录失败: {install_dir}")
                return None
    
    # 备份配置文件
    print_info("备份配置文件...")
    output, error, status = run_command(client, 'find /usr/local -name "nginx.conf" -type f -print0')
    if status != 0:
        print_error('查找 nginx.conf 失败')
        return None
    if output.strip():
        paths = output.rstrip('\0').split('\0') if '\0' in output else output.splitlines()
        for config_file in paths:
            config_copies[config_file] = _config_name(config_file)
            backup_config_path = f"{backup_dir}/{config_copies[config_file]}"
            output, error, status = run_command(client, f'cp -a {shlex.quote(str(config_file))} {shlex.quote(str(backup_config_path))}')
            if status != 0:
                print_error(f"备份配置文件失败: {config_file}")
                return None
    
    # 备份systemd服务文件
    print_info("备份systemd服务文件...")
    output, error, status = run_command(client, 'test -f /etc/systemd/system/nginx.service')
    if status == 0:
        systemd_service = "/etc/systemd/system/nginx.service"
        output, error, status = run_command(client, f'cp -a /etc/systemd/system/nginx.service {shlex.quote(str(backup_dir))}/')
        if status != 0:
            print_error("备份systemd服务文件失败")
            return None
    
    # 创建备份信息文件
    backup_info = {
        "version": current_version,
        "timestamp": timestamp,
        "backup_dir": backup_dir,
        "nginx_binary": nginx_binary,
        "install_dirs": install_dirs,
        "install_subdir": "installs",
        "config_files": list(config_copies),
        "config_copies": config_copies,
        "systemd_service": systemd_service
    }
    
    backup_info_file = f"{backup_dir}/backup_info.json"
    backup_info_json = json.dumps(backup_info, indent=2, ensure_ascii=False)
    
    # 写入备份信息文件
    output, error, status = run_command(client, f'tee {backup_info_file}', stdin_text=backup_info_json)
    if status != 0:
        print_error("创建备份信息文件失败")
        return None
    
    print_success(f"nginx备份完成！备份目录: {backup_dir}")
    return backup_info

def rollback_nginx(client):
    """回滚nginx到之前的版本"""
    print_info("查找可用的nginx备份...")
    
    # 查找备份目录
    output, _, status = run_command(client, "find /data/backups -maxdepth 1 -type d -name 'nginx_backup_*' 2>/dev/null | sort -r")
    if status != 0 or not output.strip():
        print_warning("未找到任何nginx备份")
        return
    
    backup_dirs = [p for p in output.splitlines() if re.fullmatch(r'/data/backups/nginx_backup_[\w.-]+', p)]
    if not backup_dirs:
        print_error('备份目录异常')
        return
    print_info("找到以下备份:")
    for i, backup_dir in enumerate(backup_dirs, 1):
        # 读取备份信息
        info_file = f"{backup_dir}/backup_info.json"
        output, _, status = run_command(client, f'cat {info_file} 2>/dev/null')
        if status == 0:
            try:
                backup_info = json.loads(output)
                print(f"{i}. 版本: {backup_info['version']}, 时间: {backup_info['timestamp']}")
            except:
                print(f"{i}. {posixpath.basename(str(backup_dir).strip().replace('\\', '/'))} (信息文件损坏)")
        else:
            print(f"{i}. {posixpath.basename(str(backup_dir).strip().replace('\\', '/'))} (无信息文件)")
    
    choice = menu_choice("请选择要回滚到的备份编号 (0取消): ", valid_choices=[str(i) for i in range(len(backup_dirs) + 1)], default="0")
    if choice == "0":
        print_warning("取消回滚操作")
        return
    
    selected_backup = backup_dirs[int(choice) - 1]
    print_info(f"选择备份: {selected_backup}")
    
    # 读取备份信息
    info_file = f"{selected_backup}/backup_info.json"
    output, _, status = run_command(client, f'cat {info_file}')
    if status != 0:
        print_error("无法读取备份信息文件")
        return
    
    try:
        backup_info = json.loads(output)
    except:
        print_error("备份信息文件格式错误")
        return
    
    try:
        if not isinstance(backup_info, dict) or backup_info.get('backup_dir') != selected_backup:
            raise ValueError('备份目录不匹配')
        roots = backup_info.get('install_dirs')
        if not isinstance(roots, list) or any(
            not isinstance(root, str) or not re.fullmatch(r'/usr/local/nginx[^/\r\n]*', root)
            for root in roots
        ):
            raise ValueError('Nginx 安装目录清单异常')
        subdir = backup_info.get('install_subdir', '')
        if subdir not in ('', 'installs') or (subdir and 'config_copies' not in backup_info):
            raise ValueError('Nginx 备份布局不完整')
        install_source = posixpath.join(selected_backup, subdir).rstrip('/')
        copies = _config_copies(backup_info)
        for name in copies.values():
            if run_command(client, f'test -s {shlex.quote(selected_backup + "/" + name)}')[2]:
                raise ValueError('配置副本缺失或为空：' + name)
    except ValueError as exc:
        print_error(str(exc))
        return

    # 确认回滚
    print_warning(f"即将回滚nginx到版本 {backup_info['version']}")
    print_warning("这将覆盖当前的nginx安装")
    if not confirm_yes_no(f"即将回滚nginx到版本 {backup_info['version']}\n这将覆盖当前的nginx安装\n确认回滚？", default=False):
        print_warning("取消回滚操作")
        return
    
    print_info("开始回滚nginx...")
    print_warning("回滚过程不会执行停止或杀进程操作；如需切换运行中服务，请在回滚后按提示确认重启。")
    
    # 恢复nginx二进制文件
    if backup_info.get('nginx_binary'):
        print_info("恢复nginx二进制文件...")
        output, _, status = run_command(client, f'cp -a {shlex.quote(str(selected_backup))}/nginx /usr/bin/nginx')
        if status != 0:
            print_error("恢复nginx二进制文件失败")
            return
    
    # 恢复安装目录
    if backup_info.get('install_dirs'):
        print_info("恢复nginx安装目录...")
        for install_dir in backup_info['install_dirs']:
            dir_name = posixpath.basename(str(install_dir).strip().replace('\\', '/'))
            output, _, status = run_command(client, f'cp -a {shlex.quote(install_source)}/{shlex.quote(str(dir_name))}/. {shlex.quote(str(install_dir))}/')
            if status != 0:
                print_error(f"恢复安装目录失败: {install_dir}")
                return
    
    # 恢复配置文件
    if backup_info.get('config_files'):
        print_info("恢复配置文件...")
        for config_file, name in copies.items():
            backup_config_path = f"{selected_backup}/{name}"
            output, _, status = run_command(client, f'cp -a {shlex.quote(str(backup_config_path))} {shlex.quote(str(config_file))}')
            if status != 0:
                print_error(f"恢复配置文件失败: {config_file}")
                return
    
    # 恢复systemd服务文件
    if backup_info.get('systemd_service'):
        print_info("恢复systemd服务文件...")
        output, _, status = run_command(client, f'cp -a {shlex.quote(str(selected_backup))}/nginx.service /etc/systemd/system/')
        if status == 0:
            output, _, status = run_command(client, 'systemctl daemon-reload')
    
    # 验证回滚
    print_info("验证回滚结果...")
    output, _, status = run_command(client, NGINX_VERSION_CMD)
    if status == 0:
        rolled_back_version = output.strip()
        if rolled_back_version == backup_info['version']:
            print_success(f"nginx回滚成功！当前版本: {rolled_back_version}")
            print_info("建议检查配置文件并在业务低峰期重启nginx服务")
        else:
            print_warning(f"版本不匹配，期望: {backup_info['version']}, 实际: {rolled_back_version}")
    else:
        print_error("回滚后nginx无法正常启动")
    
    # 询问是否重启nginx
    if confirm_yes_no("是否立即重启nginx服务以应用回滚？", default=False):
        print_info("重启nginx服务...")
        output, status = run_command_live(client, 'systemctl restart nginx')
        if status == 0:
            print_success("nginx服务重启成功")
        else:
            print_error("nginx服务重启失败，请检查配置")

def list_nginx_backups(client):
    print_info("查找nginx备份...")
    
    output, _, status = run_command(client, "find /data/backups -maxdepth 1 -type d -name 'nginx_backup_*' 2>/dev/null | sort -r")
    if status != 0 or not output.strip():
        print_warning("未找到任何nginx备份")
        return
    
    backup_dirs = [p for p in output.splitlines() if re.fullmatch(r'/data/backups/nginx_backup_[\w.-]+', p)]
    if not backup_dirs:
        print_error('备份目录异常')
        return
    print_success(f"找到 {len(backup_dirs)} 个备份:")
    
    for i, backup_dir in enumerate(backup_dirs, 1):
        info_file = f"{backup_dir}/backup_info.json"
        output, _, status = run_command(client, f'cat {info_file} 2>/dev/null')
        if status == 0:
            try:
                backup_info = json.loads(output)
                print(f"{i}. 版本: {backup_info['version']}, 时间: {backup_info['timestamp']}")
                print(f"   目录: {backup_dir}")
                if backup_info.get('install_dirs'):
                    print(f"   安装目录: {', '.join(backup_info['install_dirs'])}")
                print()
            except:
                print(f"{i}. {posixpath.basename(str(backup_dir).strip().replace('\\', '/'))} (信息文件损坏)")
        else:
            print(f"{i}. {posixpath.basename(str(backup_dir).strip().replace('\\', '/'))} (无信息文件)")

def manage_nginx(client):
    stable_status, info = get_stable_version("https://nginx.org/en/download.html")
    if stable_status == 0:
        stable_version = info
    else:
        print_error(info)
        return
    
    print_info("Nginx最新stable版本为：" + stable_version)
    while True:
        current_version, _, version_status = run_command(client, NGINX_VERSION_CMD)
        current_version = current_version.strip() if version_status == 0 and current_version else ""
        print("=== Nginx软件管理 ===")
        if version_status != 0 or not current_version or current_version == "":
            print(f"1. 安装 Nginx 最新稳定版 {stable_version}")
            print("2. 安装其他版本的 Nginx（手动指定版本号）")
            print("0. 返回/跳过")
            choice = menu_choice("请选择操作编号: ", valid_choices=['1', '2', '0'], default="0")
            if choice == "1":
                install_nginx(client, version=stable_version)
            elif choice == "2":
                while True:
                    input_version = input(Fore.MAGENTA + "请输入要安装的Nginx版本号 (例如 1.28.1): ").strip()
                    input_status, version = get_stable_version("https://nginx.org/en/download.html", input_version)
                    if input_status == 0:
                        break
                    else:
                        print_error(version)
                eol = get_eol_date("nginx", version)
                if eol != "Unknown":
                    print_warning(f"注意: {eol}")
                install_nginx(client, version=input_version)
            elif choice == "0":
                break
            else:
                print("无效选项，请重新输入")
        else:
            print_success("当前Nginx版本：" + current_version)
            print_info("Nginx最新稳定版为：" + stable_version)
            is_latest_stable = current_version == stable_version

            menu_actions = []
            if not is_latest_stable:
                menu_actions.append(("升级 Nginx 到最新稳定版", "upgrade"))
            menu_actions.extend([
                ("备份当前 Nginx 版本", "backup"),
                ("回滚 Nginx 到之前版本", "rollback"),
                ("查看所有备份", "list_backups"),
            ])

            for index, (label, _) in enumerate(menu_actions, 1):
                print(f"{index}. {label}")
            print("0. 返回/跳过")
            valid_choices = [str(i) for i in range(1, len(menu_actions) + 1)] + ['0']
            choice = menu_choice("请选择操作编号: ", valid_choices=valid_choices, default="0")
            if choice == "0":
                break
            action = menu_actions[int(choice) - 1][1]
            if action == "upgrade":
                upgrade_nginx(client, version=stable_version)
            elif action == "backup":
                backup_nginx(client)
            elif action == "rollback":
                rollback_nginx(client)
            elif action == "list_backups":
                list_nginx_backups(client)

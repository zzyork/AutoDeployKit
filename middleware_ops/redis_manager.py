import os
import json
import datetime
import re
import shlex
import tempfile
import typer

from colorama import Fore
from utils.file_utils import CONFIG_DIR, download_file, upload_file, upload_file_with_vars, get_stable_version, remote_download_or_upload
from utils.output import print_info, print_error, print_success, print_warning
from utils.ssh_utils import run_command, run_command_live
from utils.choice import confirm_yes_no, menu_choice


def _format_redis_value(value: str, *, quote: bool = False) -> str:
    """Format one value for Redis's configuration-file parser."""
    if "\n" in value or "\r" in value:
        raise ValueError("Redis配置值不能包含换行符")
    if quote or re.search(r"[\s#\\\"]", value):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return value


def _format_systemd_env_value(value: str) -> str:
    """Format one value for a systemd EnvironmentFile assignment."""
    if "\n" in value or "\r" in value:
        raise ValueError("systemd环境变量值不能包含换行符")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _render_redis_config(redis_config: str, config_items: list[tuple[str, str]]) -> str:
    """Replace every example or active occurrence of each Redis directive."""
    for key, value in config_items:
        pattern = re.compile(
            r"(?m)^[ \t]*(?:#[ \t]*)?" + re.escape(key) + r"(?:[ \t]+.*)?$"
        )
        formatted_value = _format_redis_value(value, quote=key == "requirepass")
        replacement = key + " " + formatted_value
        matches = list(pattern.finditer(redis_config))
        if not matches:
            redis_config = redis_config.rstrip() + "\n" + replacement
            continue

        for match in reversed(matches[1:]):
            redis_config = redis_config[:match.start()] + redis_config[match.end():]
        match = pattern.search(redis_config)
        assert match is not None
        redis_config = redis_config[:match.start()] + replacement + redis_config[match.end():]
    return redis_config.rstrip() + "\n"


def _read_redis_password() -> str:
    """读取 Redis 密码，仅回显星号。"""
    typer.echo(Fore.MAGENTA + "请输入Redis密码：", nl=False)
    password = []
    try:
        while True:
            chars = typer.getchar(echo=False)
            if chars.startswith(("\x00", "\xe0", "\x1b")):
                continue
            for char in chars:
                if char in ("\r", "\n"):
                    return "".join(password).strip()
                if char in ("\b", "\x7f"):
                    if password:
                        password.pop()
                        typer.echo("\b \b", nl=False)
                elif char.isprintable():
                    password.append(char)
                    typer.echo("*", nl=False)
    finally:
        typer.echo()


def install_redis(client, version=None):
    if not version:
        print_error("未获取到 Redis 版本号，无法继续安装")
        return None

    print_info("Redis最新发行版为：" + version)
    if confirm_yes_no("是否确定安装？", default=False):
        # 提示输入Redis安装目录
        default_install_path = "/usr/local/redis" + '.'.join(version.split('.')[:2])
        install_path = input(Fore.MAGENTA + f"请输入Redis安装目录 (默认: {default_install_path}): ").strip()
        if not install_path:
            install_path = default_install_path
        print_info("Redis将安装到: " + install_path)

        default_log_file = "/var/log/redis/redis-server.log"
        log_file = input(Fore.MAGENTA + f"请输入Redis日志文件 (默认: {default_log_file}): ").strip()
        if not log_file:
            log_file = default_log_file
        log_parent_dir = log_file.rstrip("/").rsplit("/", 1)[0] or "/"
        print_info("Redis日志文件: " + log_file + "\n")

        default_data_dir = "/data/redis/"
        data_dir = input(Fore.MAGENTA + f"请输入Redis数据目录 (默认: {default_data_dir}): ").strip()
        if not data_dir:
            data_dir = default_data_dir
        print_info("Redis数据目录: " + data_dir + "\n")

        redis_password = _read_redis_password()
        while not redis_password:
            print_error("Redis密码不能为空！")
            redis_password = _read_redis_password()
        
        print_info("开始安装Redis " + version + "......\n")

        print_info("创建redis用户和用户组")
        run_command_live(client, 'getent group redis || groupadd -r redis')
        run_command_live(client, 'id -u redis &>/dev/null || useradd -r -g redis redis')

        print_info("安装依赖")
        run_command_live(client, 'dnf -y install -y gcc')
        print_success("perl安装完成。\n")

        print_info("开始下载源码包并编译安装")
        local_path = os.path.join("packages", "redis-" + version + ".tar.gz")
        url = "http://download.redis.io/releases/redis-" + version + ".tar.gz"
        remote_path = "/usr/local/src/redis-" + version + ".tar.gz"

        if not remote_download_or_upload(client, url, local_path, remote_path):
            return None

        source_dir = "/usr/local/src/redis-" + version
        config_dir = install_path.rstrip("/") + "/conf"
        config_path = config_dir + "/redis.conf"

        cmds = [
            "tar zxf " + shlex.quote(remote_path) + " -C /usr/local/src/",
            "cd " + shlex.quote(source_dir) + " && make && make install PREFIX=" + shlex.quote(install_path),
            "ln -fs " + shlex.quote(install_path.rstrip("/") + "/bin/redis-server") + " /usr/bin/redis-server",
            "ln -fs " + shlex.quote(install_path.rstrip("/") + "/bin/redis-cli") + " /usr/bin/redis-cli",
            "mkdir -p " + shlex.quote(config_dir),
            "chown root:redis "
            + " ".join(
                shlex.quote(path)
                for path in (
                    install_path.rstrip("/"),
                    install_path.rstrip("/") + "/bin",
                    config_dir,
                )
            ),
            "chmod 750 "
            + " ".join(
                shlex.quote(path)
                for path in (
                    install_path.rstrip("/"),
                    install_path.rstrip("/") + "/bin",
                    config_dir,
                )
            ),
            "cp " + shlex.quote(source_dir + "/redis.conf") + " " + shlex.quote(config_path),
            "mkdir -p " + shlex.quote(data_dir) + " && chown redis:redis " + shlex.quote(data_dir),
            "mkdir -p " + shlex.quote(log_parent_dir) + " && chown redis:redis " + shlex.quote(log_parent_dir),
        ]

        cmd_status = 0
        for cmd in cmds:
            output, cmd_status = run_command_live(client, cmd)
            if cmd_status != 0 :
                print_error(f"命令执行失败: {cmd}")
                print_warning("中止当前操作，返回上一级菜单\n")
                break

        if cmd_status == 0:
            redis_config, config_error, config_status = run_command(client, "cat " + shlex.quote(config_path))
            if config_status != 0 or not redis_config:
                print_error("读取redis.conf失败: " + (config_error or config_path))
                return None

            config_items = [
                ("bind", "0.0.0.0"),
                ("protected-mode", "yes"),
                ("logfile", log_file),
                ("dir", data_dir.rstrip("/")),
                ("requirepass", redis_password),
            ]
            try:
                redis_config = _render_redis_config(redis_config, config_items)
            except ValueError as e:
                print_error("redis.conf配置值无效: " + str(e))
                return None

            tmpfile_path = None
            try:
                with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n") as tmpfile:
                    tmpfile.write(redis_config.rstrip() + "\n")
                    tmpfile_path = tmpfile.name
                upload_file(client, tmpfile_path, config_path)
            except Exception as e:
                print_error("redis.conf配置失败: " + str(e))
                return None
            finally:
                if tmpfile_path:
                    try:
                        os.remove(tmpfile_path)
                    except Exception:
                        pass

            _, config_chown_error, config_chown_status = run_command(client, "chown redis:redis " + shlex.quote(config_path))
            if config_chown_status != 0:
                print_error("redis.conf属主调整失败: " + (config_chown_error or config_path))
            _, config_mode_error, config_mode_status = run_command(client, "chmod 600 " + shlex.quote(config_path))
            if config_mode_status != 0:
                print_error("redis.conf权限调整失败: " + (config_mode_error or config_path))
            print_success("✓ redis.conf配置完成: " + config_path + "\n")

            current_version = _installed_version(client)
            if not current_version:
                print_error('无法验证 Redis 版本')
                return None
            print_info("安装完成！当前redis版本：" + current_version)
            if confirm_yes_no("\n是否配置systemd守护进程？", default=False):
                local_path = os.path.join(CONFIG_DIR, "redis", "redis.service")
                remote_path = "/etc/systemd/system/redis.service"
                password_env_path = config_dir + "/redis-password.env"
                password_tmp_path = None
                try:
                    with tempfile.NamedTemporaryFile(
                        "w", delete=False, encoding="utf-8", newline="\n"
                    ) as password_tmp:
                        password_tmp.write(
                            "REDISCLI_AUTH="
                            + _format_systemd_env_value(redis_password)
                            + "\n"
                        )
                        password_tmp_path = password_tmp.name
                    upload_file(client, password_tmp_path, password_env_path, force=True)
                except (OSError, ValueError, RuntimeError) as e:
                    print_error("Redis密码环境文件配置失败: " + str(e))
                    return None
                finally:
                    if password_tmp_path:
                        try:
                            os.remove(password_tmp_path)
                        except OSError:
                            pass

                _, password_chown_error, password_chown_status = run_command(
                    client,
                    "chown redis:redis " + shlex.quote(password_env_path),
                )
                if password_chown_status != 0:
                    print_error("Redis密码环境文件属主调整失败: " + (password_chown_error or password_env_path))
                    return None
                _, password_mode_error, password_mode_status = run_command(
                    client,
                    "chmod 600 " + shlex.quote(password_env_path),
                )
                if password_mode_status != 0:
                    print_error("Redis密码环境文件权限调整失败: " + (password_mode_error or password_env_path))
                    return None

                upload_file_with_vars(
                    client,
                    local_path,
                    remote_path,
                    {
                        "install_path": install_path,
                        "config_path": config_path,
                        "password_env_path": password_env_path,
                    },
                )
                
                # 执行systemd相关命令
                systemd_cmds = [
                    "systemctl daemon-reload",
                    "systemctl enable --now redis",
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

_REDIS_UNIT = "/etc/systemd/system/redis.service"
_BACKUPS = "/data/backups"


def _checked(client, command, **kwargs):
    out, err, status = run_command(client, command, **kwargs)
    if status != 0 or err or not isinstance(out, str):
        raise ValueError(f"命令失败或返回异常: {command}")
    return out.strip()


def _redis_files(client):
    server = _checked(client, "readlink -e /usr/bin/redis-server")
    if not re.fullmatch(r"(?:/[\w.+-]+)+/bin/redis-server", server) or '..' in server.split('/'):
        raise ValueError("无法确定 Redis 安装目录")
    root = server.removesuffix('/bin/redis-server')
    files = {
        'redis-server': server,
        'redis-cli': f'{root}/bin/redis-cli',
        'redis.conf': f'{root}/conf/redis.conf',
        'redis-password.env': f'{root}/conf/redis-password.env',
        'redis.service': _REDIS_UNIT,
    }
    if _checked(client, "readlink -e /usr/bin/redis-cli") != files['redis-cli']:
        raise ValueError("Redis 服务端与客户端安装目录不一致")
    unit = _checked(client, f"cat {_REDIS_UNIT}").splitlines()
    if (f"ExecStart={server} {files['redis.conf']}" not in unit or
            f"EnvironmentFile={files['redis-password.env']}" not in unit):
        raise ValueError("服务配置与项目安装路径不一致")
    return files


def _version(client, files):
    server = _checked(client, files['redis-server'] + ' --version')
    match = re.search(r'\bv=(\d+\.\d+\.\d+)\b', server)
    if not match or _checked(client, files['redis-cli'] + ' --version') != 'redis-cli ' + match[1]:
        raise ValueError("Redis 版本异常或不一致")
    return match[1]


def _permissions(client, files):
    attrs = {}
    for name, path in files.items():
        value = _checked(client, f"stat -c '%u %g %a' {path}")
        if not re.fullmatch(r'[0-9]+ [0-9]+ [0-7]{3}', value):
            raise ValueError(f'文件权限异常: {path}')
        attrs[name] = value
    return attrs


def _hashes(client, files):
    result = {}
    for name, path in files.items():
        if _checked(client, f'readlink -e {path}') != path:
            raise ValueError(f"路径不存在或包含符号链接: {path}")
        _checked(client, f'test -f {path}')
        _checked(client, f'test -s {path}')
        if name in ('redis-cli', 'redis-server'):
            _checked(client, f'test -x {path}')
        digest = _checked(client, f'sha256sum {path}').split()
        if len(digest) != 2 or digest[1] != path or not re.fullmatch('[a-f0-9]{64}', digest[0]):
            raise ValueError(f"校验和异常: {path}")
        result[name] = digest[0]
    return result


def _verify_backup(client, directory, files):
    info = json.loads(_checked(client, f'cat {directory}/backup_info.json'))
    if not isinstance(info, dict) or info.get('format') != 2:
        raise ValueError('旧版或损坏的 Redis 备份，缺少完整性清单，禁止自动回滚')
    if (info.get('files') != files or info.get('backup_dir') != directory or
            not re.fullmatch(r'\d+\.\d+\.\d+', info.get('version', '')) or
            directory != f"{_BACKUPS}/redis_backup_{info['version']}_{info.get('timestamp')}"):
        raise ValueError('备份路径、版本或安装布局不匹配')
    copies = {name: f'{directory}/{name}' for name in files}
    if (_hashes(client, copies) != info.get('sha256') or
            _permissions(client, copies) != info.get('permissions')):
        raise ValueError('Redis 备份内容损坏')
    return info


def backup_redis(client):
    try:
        files = _redis_files(client)
        version = _version(client, files)
        timestamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        directory = f'{_BACKUPS}/redis_backup_{version}_{timestamp}'
        info = dict(format=2, version=version, timestamp=timestamp, backup_dir=directory,
                    files=files, sha256=_hashes(client, files), permissions=_permissions(client, files))
        commands = [f'mkdir -p {_BACKUPS}', f'mkdir -m 700 {directory}']
        commands.extend(f'cp -aT {path} {directory}/{name}' for name, path in files.items())
        manifest = f'tee {directory}/backup_info.json'
        print_info('\n'.join([*commands, manifest, json.dumps(info, indent=2)]))
        if not confirm_yes_no('仅备份 Redis 程序、配置、密码环境和服务文件，确认执行？', default=False):
            return
        for command in commands:
            _checked(client, command)
        if _hashes(client, {name: f'{directory}/{name}' for name in files}) != info['sha256']:
            raise ValueError('副本校验失败')
        _checked(client, manifest, stdin_text=json.dumps(info) + '\n')
        if _verify_backup(client, directory, files) != info:
            raise ValueError('备份清单回读不一致')
        print_info(f'Redis 备份已校验: {directory}')
        return info
    except Exception as exc:
        print_error(f'Redis 备份失败: {exc}')


def list_redis_backups(client):
    try:
        out = _checked(client, f"find {_BACKUPS} -maxdepth 1 -type d -name 'redis_backup_*'")
        dirs = sorted((p for p in out.splitlines() if re.fullmatch(
            r'/data/backups/redis_backup_[\w.-]+', p)), reverse=True)
        for i, directory in enumerate(dirs, 1):
            print_info(f'{i}. {directory}（选择后校验，旧版清单不支持自动回滚）')
        if not dirs:
            print_warning('未找到 Redis 备份')
        return dirs
    except Exception as exc:
        print_error(f'读取 Redis 备份失败: {exc}')
        return []


def _restore_commands(info):
    commands = []
    for name, path in info['files'].items():
        owner, group, mode = info['permissions'][name].split()
        attrs = f'-o {owner} -g {group} -m {mode}'
        commands.append(f"install -T {attrs} {info['backup_dir']}/{name} {path}")
    return commands


def _active(client, files):
    if _checked(client, 'systemctl is-active redis.service') != 'active':
        raise ValueError('Redis 服务状态异常')
    pid = _checked(client, 'systemctl show -p MainPID --value redis.service')
    if not re.fullmatch('[1-9][0-9]*', pid) or _checked(client, f'readlink /proc/{pid}/exe') != files['redis-server']:
        raise ValueError('Redis 运行文件与安装路径不符')


def _restore(client, info):
    for command in _restore_commands(info):
        _checked(client, command)
    files = info['files']
    if (_hashes(client, files) != info['sha256'] or _permissions(client, files) != info['permissions'] or
            _redis_files(client) != files or
            _version(client, files) != info['version']):
        raise ValueError('恢复文件或版本校验失败')
    _checked(client, 'systemctl daemon-reload')
    _checked(client, 'systemctl restart redis.service')
    _active(client, files)


def rollback_redis(client):
    dirs = list_redis_backups(client)
    if not dirs:
        return
    choice = menu_choice('选择 Redis 备份编号（0 取消）: ',
                         valid_choices=[str(i) for i in range(len(dirs) + 1)], default='0')
    if choice == '0':
        return
    try:
        files = _redis_files(client)
        directory = dirs[int(choice) - 1]
        target = _verify_backup(client, directory, files)
        if _permissions(client, files) != target['permissions']:
            raise ValueError('备份与当前文件属主或权限不同，请人工核查')
        _active(client, files)
        if _hashes(client, files) == target['sha256'] and _version(client, files) == target['version']:
            print_info('当前 Redis 文件和版本与备份一致，跳过回滚')
            return
        if not _checked(client, 'command -v install'):
            raise ValueError('缺少 install')
        print_warning('回滚前需备份当前文件，供失败时恢复')
        original = backup_redis(client)
        if not original or original['files'] != files:
            return
        for label, info in [('回滚', target), ('失败后恢复', original)]:
            print_info(f"{label} Redis {info['version']}\n" + '\n'.join(_restore_commands(info)) +
                       '\nsystemctl daemon-reload\nsystemctl restart redis.service')
        if not confirm_yes_no('确认覆盖程序、配置、密码和服务文件并重启，失败时执行上述恢复？', default=False):
            return
        for info in (target, original):
            if _verify_backup(client, info['backup_dir'], files) != info:
                raise ValueError('备份发生变化')
        if (_redis_files(client) != files or _hashes(client, files) != original['sha256'] or
                _permissions(client, files) != original['permissions'] or original['permissions'] != target['permissions']):
            raise ValueError('当前 Redis 文件发生变化')
        _active(client, files)
        try:
            _restore(client, target)
        except (Exception, KeyboardInterrupt) as exc:
            print_error(f"回滚失败: {exc}，尝试从 {original['backup_dir']} 恢复")
            _restore(client, original)
            print_warning('已恢复并验证回滚前的 Redis 服务')
            return
        print_success(f"Redis 已回滚到 {target['version']}，服务运行中")
    except (Exception, KeyboardInterrupt) as exc:
        print_error(f'Redis 回滚未完成，请核查服务与备份: {exc}')


def _installed_version(client):
    for executable in ('/usr/bin/redis-cli', 'redis-cli'):
        output, _, status = run_command(client, executable + ' --version')
        match = re.fullmatch(r'redis-cli (\d+\.\d+\.\d+).*', output.strip())
        if status == 0 and match:
            return match[1]
    return ''


def manage_redis(client):
    stable_status, info = get_stable_version("http://download.redis.io/releases/", "7.4")
    if stable_status == 0:
        stable_version = info
    else:
        print_error(info)
        return
    print_info("Redis最新稳定版为：" + stable_version)
    while True:
        current_version = _installed_version(client)
        print("=== Redis软件管理 ===")
        if not current_version:
            print("1. 安装 Redis 最新稳定版")
            # TODO: 未来可添加选择版本安装功能
            print("0. 返回/跳过")
            choice = menu_choice("请选择操作编号: ", valid_choices=['1', '0'], default="0")
            if choice == "1":
                install_redis(client, stable_version)
            elif choice == "0":
                break
            else:
                print("无效选项，请重新输入")
        else:
            print_success("当前Redis版本：" + current_version)
            print("1. 备份当前 Redis 版本")
            print("2. 回滚 Redis 到之前版本")
            print("3. 查看所有备份")
            print("0. 返回/跳过")
            choice = menu_choice("请选择操作编号: ", valid_choices=['1', '2', '3', '0'], default="0")
            if choice == "1":
                backup_redis(client)
            elif choice == "2":
                rollback_redis(client)
            elif choice == "3":
                list_redis_backups(client)
            elif choice == "0":
                break
            else:
                print("无效选项，请重新输入")

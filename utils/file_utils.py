import gzip
import lzma
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
import stat
import os
import posixpath
import re
import shlex
from contextlib import closing
import zlib
import tempfile
import time
from pathlib import Path
from string import Template
import hashlib
import difflib
from datetime import datetime, timezone

import requests
from paramiko import SSHClient, SSHException
from utils.choice import confirm_yes_no
from utils.output import _sensitive, print_error, print_info, print_success, print_warning
from utils.ssh_utils import _build_remote_command, change_preview, check_result, run_command, run_command_live

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"


def get_local_md5(filepath: str | Path) -> str:
    """计算本地文件的 MD5 哈希值"""
    with open(filepath, 'rb') as f:
        return hashlib.file_digest(f, 'md5').hexdigest()

def get_remote_md5(client: SSHClient, remote_path: str) -> str:
    output, _, status = run_command(client, f"md5sum -- {shlex.quote(str(remote_path))}")
    return output.split()[0] if not status and output else ''

def _verify_package(digest, expected=None):
    if not isinstance(digest, str) or not re.fullmatch('[a-f0-9]{64}', digest):
        raise RuntimeError('安装包 SHA256 格式错误')
    if digest == hashlib.sha256(b'').hexdigest():
        raise RuntimeError('安装包为空')
    if expected is not None and digest != expected:
        raise RuntimeError('安装包 SHA256 与预期摘要不符')


def _cached_package(path, expected):
    if not os.path.isfile(path) or os.path.islink(path):
        return False
    with open(path, 'rb') as cached:
        return hashlib.file_digest(cached, 'sha256').hexdigest() == expected


def _release_digest(url, manifest):
    base, filename = url.rsplit('/', 1)
    redis = manifest == 'redis-hashes'
    source = 'https://raw.githubusercontent.com/redis/redis-hashes/master/README' if redis else f'{base}/{manifest}'
    with requests.get(source, timeout=(5, 30)) as response:
        response.raise_for_status()
        if response.status_code != 200 or 'Content-Range' in response.headers:
            raise RuntimeError('发行清单响应不完整')
        matches = []
        for line in response.text.splitlines():
            if redis:
                fields = line.split()
                if len(fields) >= 4 and fields[:3] == ['hash', filename, 'sha256']:
                    matches.append(fields[3].lower())
                continue
            fields = line.split(maxsplit=1)
            if len(fields) == 2 and fields[1].removeprefix('*') == filename:
                matches.append(fields[0].lower())
    if len(matches) != 1 or not re.fullmatch('[a-f0-9]{64}', matches[0]):
        raise RuntimeError('发行清单缺少唯一有效的 SHA256')
    return matches[0]


def _compression_to_check(path, expected):
    if expected is not None:
        return None
    if str(path).endswith(('.tar.gz', '.tgz')):
        return 'gzip'
    if str(path).endswith('.tar.xz'):
        return 'xz'
    return None


def download_file(url: str, dest: str | Path, *, expected_sha256: str | None = None) -> bool:
    return bool(_download_digest(url, dest, expected_sha256))


def _download_digest(url, dest, expected):
    if os.path.islink(dest) or (os.path.exists(dest) and not os.path.isfile(dest)):
        raise RuntimeError('下载目标必须是普通文件')
    if expected is None:
        print_warning('缺少发行方摘要，重新下载并检查传输完整性，无法验证发行来源')
    else:
        _verify_package(expected)
        if _cached_package(dest, expected):
            return expected
        if os.path.isfile(dest):
            print_warning('缓存与发行方摘要不符，重新下载')

    # 确保目标目录存在
    dest_dir = os.path.dirname(dest)
    if dest_dir and not os.path.exists(dest_dir):
        try:
            os.makedirs(dest_dir, exist_ok=True)
            print_info(f"创建目录: {dest_dir}")
        except OSError as e:
            print_error(f"无法创建目录 {dest_dir}: {e}")
            return False

    partial_path = None
    try:
        print_info(f'开始下载到: {dest}')
        with closing(requests.get(url, headers={'User-Agent': 'Mozilla/5.0'}, stream=True, timeout=30)) as r:
            r.raise_for_status()
            if r.status_code == 206 or 'Content-Range' in r.headers:
                raise RuntimeError('拒绝部分下载响应')
            if 'text/html' in r.headers.get('Content-Type', '').lower():
                raise RuntimeError('下载返回 HTML 页面')
            length = None if r.headers.get('Content-Encoding') else r.headers.get('Content-Length')
            if length is not None and not re.fullmatch('[0-9]+', length):
                raise RuntimeError('下载响应长度无效')
            total_size = int(length) if length is not None else None
            downloaded = 0
            checksum = hashlib.sha256()
            start = last_print = time.monotonic()
            filename = os.path.basename(dest)

            def progress(now, end):
                size = downloaded / 1024 ** 2
                speed = size / max(now - start, 1e-6)
                amount = f'{size:.2f} MB'
                if total_size:
                    amount = f'{downloaded / total_size:6.2%} ({size:.2f}/{total_size / 1024 ** 2:.2f} MB)'
                print(f'\rDownloading {filename}: {amount} {speed:.2f} MB/s', end=end, flush=True)

            with tempfile.NamedTemporaryFile(dir=dest_dir or '.', delete=False) as f:
                partial_path = f.name
                for chunk in r.iter_content(chunk_size=8192):
                    f.write(chunk)
                    checksum.update(chunk)
                    downloaded += len(chunk)
                    now = time.monotonic()
                    if now - last_print >= 0.2:
                        progress(now, '')
                        last_print = now
            if total_size is not None and downloaded != total_size:
                raise RuntimeError(f'下载不完整: 预期 {total_size} 字节，实际 {downloaded} 字节')
            progress(time.monotonic(), '\n')
        digest = checksum.hexdigest()
        _verify_package(digest, expected)
        compression = _compression_to_check(dest, expected)
        if compression:
            opener = gzip.open if compression == 'gzip' else lzma.open
            with opener(partial_path, 'rb') as archive:
                if not archive.read(1):
                    raise RuntimeError('压缩包内容为空')
                while archive.read(1024 * 1024):
                    pass
        os.replace(partial_path, dest)
        partial_path = None
        
        print_info(f"下载完成: {dest} ({downloaded / 1024 / 1024:.2f} MB)")
        return digest
    except requests.exceptions.RequestException as e:
        raise RuntimeError(f"网络错误: {type(e).__name__}")
    except (gzip.BadGzipFile, zlib.error, EOFError, lzma.LZMAError) as e:
        raise RuntimeError('压缩包损坏或截断') from e
    except IOError as e:
        raise RuntimeError(f"文件写入错误: {e}")
    finally:
        if partial_path is not None:
            try:
                os.remove(partial_path)
            except OSError as exc:
                print_warning(f"无法清理本地下载临时文件 {partial_path}: {exc}")

# ponytail: 固定锁池减少同进程竞争，跨进程由独占创建或无覆盖链接保护。
_upload_locks = [threading.Lock() for _ in range(32)]


def _checksum(client, path):
    fields = check_result(run_command(client, f'sha256sum -- {shlex.quote(str(path))}'))[0].split()
    if not fields or not re.fullmatch('[a-f0-9]{64}', fields[0]):
        raise RuntimeError('无法获取远端文件摘要')
    return fields[0]


def _missing(client, remote_path, sensitive):
    path = shlex.quote(str(remote_path))
    if not str(remote_path).startswith('/') or any(c in str(remote_path) for c in '\r\n\x00'):
        raise ValueError('上传目标必须是绝对路径')
    if any(not char.isprintable() for char in str(remote_path)):
        raise ValueError('上传路径包含控制字符')
    if posixpath.normpath(str(remote_path)) != str(remote_path) or str(remote_path).startswith('//'):
        raise ValueError('上传路径必须规范化')
    if sensitive and str(remote_path).startswith(('/tmp/', '/var/tmp/', '/dev/shm/')):
        raise RuntimeError('拒绝在公共临时目录或非规范路径部署敏感配置')
    if check_result(run_command(client, f'test -L {path}'), (0, 1))[2] == 0:
        raise RuntimeError('拒绝写入符号链接')
    if check_result(run_command(client, f'test -e {path}'), (0, 1))[2]:
        return True
    check_result(run_command(client, f'test -f {path}'))
    return False


def check_upload_target(
    client: SSHClient, remote_path: str, digest: str, *, sensitive: bool = False
) -> bool:
    if _missing(client, remote_path, sensitive):
        return True
    path = shlex.quote(str(remote_path))
    if _checksum(client, remote_path) != digest:
        raise RuntimeError(f'目标已存在，无法安全覆盖：{remote_path}')
    if sensitive and check_result(run_command(client, f'stat -c %a -- {path}'))[0] != '600':
        raise RuntimeError('已有配置权限不是 0600，拒绝复用')
    return False


@dataclass(frozen=True)
class _FileState:
    device: int
    inode: int
    mode: int
    uid: int
    gid: int
    digest: str


def _state(client, name):
    command = shlex.join(['stat', '-c', '%d %i %f %u %g', '--', name])
    fields = check_result(run_command(client, command))[0].split()
    if len(fields) != 5 or not stat.S_ISREG(int(fields[2], 16)):
        raise RuntimeError('配置目标必须是普通文件')
    return _FileState(int(fields[0]), int(fields[1]), int(fields[2], 16) & 0o7777,
                      int(fields[3]), int(fields[4]), _checksum(client, name))


def _trusted_directory(client, directory):
    quoted = shlex.quote(directory)
    mode = check_result(run_command(client, f'stat -Lc %a -- {quoted}'))[0]
    if not re.fullmatch('[0-7]{3,4}', mode) or int(mode, 8) & 0o022:
        raise RuntimeError('配置目录允许组或其他用户写入，拒绝部署')
    if check_result(run_command(client, f'realpath -e -- {quoted}'))[0] != directory:
        raise RuntimeError('拒绝通过目录链接替换配置')


@dataclass(frozen=True)
class _Replacement:
    client: object
    name: str
    original: _FileState
    digest: str
    sensitive: bool
    private: str
    staged: _FileState

    @property
    def commands(self) -> tuple[str, str, str, str]:
        target = shlex.quote(self.private)
        mode = 0o600 if self.sensitive else self.original.mode
        return (
            f'dd bs=256K of={target} oflag=nofollow conv=fsync,nocreat',
            f'chown -- {self.original.uid}:{self.original.gid} {target}',
            f'chmod {mode:o} -- {target}',
            f'mv --no-copy -fT -- {target} {shlex.quote(self.name)}',
        )


def prepare_config(
    client: SSHClient, remote_path: str, content: str | bytes, *,
    sensitive: bool = False, force: bool = False,
) -> _Replacement | None:
    """先确认替换计划。新建或复用时返回 None，发布时仍需检查目标。"""
    name = str(remote_path)
    data = content.encode('utf-8') if isinstance(content, str) else content
    digest = hashlib.sha256(data).hexdigest()
    if _missing(client, name, sensitive):
        return None
    original = _state(client, name)
    if original.digest == digest and not force and (not sensitive or original.mode == 0o600):
        return None
    if posixpath.basename(name) != '.vimrc' and not name.endswith((
        '.conf', '.cnf', '.ini', '.env', '.service', '.socket', '.repo', '.json', '.yaml', '.yml',
    )):
        raise RuntimeError('目标不是支持的配置文件，无法安全覆盖')
    if original.mode & 0o7111 or b'\x00' in data:
        raise RuntimeError('仅允许替换非可执行的文本配置')
    directory = posixpath.dirname(name)
    _trusted_directory(client, directory)
    if '--no-copy' not in check_result(run_command(client, 'mv --help'))[0]:
        raise RuntimeError('远端 mv 缺少 --no-copy，无法安全覆盖')
    label = getattr(client, '_target_label', None)
    if not label:
        raise RuntimeError('缺少 SSH 目标标识，无法安全覆盖')
    preview = []
    for line in data.decode('utf-8').splitlines():
        if _sensitive.search(line) or (sensitive and not re.match(r'^ *[a-zA-Z_][a-zA-Z_0-9.-]* *=', line)):
            preview.append('<已隐藏>')
        elif sensitive:
            preview.append(line.split('=', 1)[0] + '=<已隐藏>')
        else:
            preview.append(line)
    pattern = shlex.quote(posixpath.join(directory, '.adk-XXXXXXXXXXXX'))
    print_info(f'目标 {label}，配置 {name}，原 SHA256 {original.digest}，新 SHA256 {digest}\n'
               + '\n'.join(preview) + '\n' + _build_remote_command(client, f'mktemp -- {pattern}'),
               log_output=False)
    if not confirm_yes_no('确认在目标目录创建私有暂存文件？', default=False):
        raise RuntimeError('已取消，无法安全覆盖')
    private = _stage_file(client, name, True, confirmed=True)
    staged = _state(client, private)
    if staged.device != original.device or staged.mode != 0o600 or staged.digest != hashlib.sha256(b'').hexdigest():
        raise RuntimeError('暂存文件状态异常')
    plan = _Replacement(client, name, original, digest, sensitive, private, staged)
    print_info(f'目标 {label}，替换 {name}，原权限 {original.mode:04o}，属主 {original.uid}:{original.gid}\n'
               + '\n'.join(_build_remote_command(client, cmd) for cmd in plan.commands), log_output=False)
    if not confirm_yes_no('确认写入并原子替换上述单个配置？', default=False):
        raise RuntimeError('已取消配置替换')
    return plan


def _replace(plan, source):
    client, name, old = plan.client, plan.name, plan.original
    directory = posixpath.dirname(name)
    if (posixpath.dirname(plan.private) != directory or
            not re.fullmatch(r'[.]adk-[a-zA-Z0-9]{12}', posixpath.basename(plan.private))):
        raise RuntimeError('拒绝非同目录暂存文件')
    _trusted_directory(client, directory)
    if _state(client, name) != old:
        raise RuntimeError('确认期间目标已变化，无法安全覆盖')
    if (_state(client, plan.private) != plan.staged or
            check_result(run_command(client, f'stat -c %h -- {shlex.quote(plan.private)}'))[0] != '1'):
        raise RuntimeError('确认期间暂存文件已变化')
    write, owner, permissions, publish = plan.commands
    check_result(run_command(client, write, stdin_text=source))
    written = _state(client, plan.private)
    if written != _FileState(plan.staged.device, plan.staged.inode, 0o600,
                             plan.staged.uid, plan.staged.gid, plan.digest):
        raise RuntimeError('上传摘要校验失败')
    for cmd in (owner, permissions):
        check_result(run_command(client, cmd))
    expected = _FileState(old.device, plan.staged.inode, 0o600 if plan.sensitive else old.mode,
                          old.uid, old.gid, plan.digest)
    if (check_result(run_command(client, f'stat -c %h -- {shlex.quote(plan.private)}'))[0] != '1'
            or _state(client, plan.private) != expected or _state(client, name) != old):
        raise RuntimeError('发布前文件已变化，无法安全覆盖')
    try:
        check_result(run_command(client, publish))
        if _state(client, name) != expected:
            raise RuntimeError('发布结果不一致')
    except (OSError, SSHException, RuntimeError, ValueError) as exc:
        raise RuntimeError(f'替换结果未确认，请先核对 {name} 的摘要、权限和属主') from exc


def _confirm_write(client, description, *commands):
    print_info(change_preview(client, description, *commands), log_output=False)
    if not confirm_yes_no('确认执行以上写入？', default=False):
        raise RuntimeError('已取消文件写入')


def _stage_file(client, remote_path, sensitive, *, confirmed=False):
    directory = posixpath.dirname(str(remote_path))
    if sensitive:
        _trusted_directory(client, directory)
    prefix = posixpath.join(directory, '.adk-')
    command = f'mktemp -- {shlex.quote(prefix + "XXXXXXXXXXXX")}'
    if not confirmed:
        _confirm_write(client, f'为 {remote_path} 创建同目录暂存文件', command)
    private = check_result(run_command(client, command))[0]
    if not re.fullmatch(re.escape(prefix) + '[a-zA-Z0-9]{12}', private):
        raise RuntimeError('无法确认私有文件路径')
    target = shlex.quote(private)
    if (check_result(run_command(client, f'stat -c %a -- {target}'))[0] != '600' or
            check_result(run_command(client, f'stat -c %h -- {target}'))[0] != '1'):
        raise RuntimeError('无法限制暂存文件权限')
    return private


def _publish(client, private, remote_path, digest, sensitive):
    target = shlex.quote(private)
    commands = []
    if not sensitive:
        commands.append(f'chmod 644 -- {target}')
    commands.append(f'ln -T -- {target} {shlex.quote(str(remote_path))}')
    _confirm_write(client, f'独占发布 {remote_path}，SHA256 {digest}', *commands)
    for command in commands:
        check_result(run_command(client, command))
    if _checksum(client, remote_path) != digest:
        raise RuntimeError('发布后摘要校验失败')


class _PlanMode(Enum):
    AUTO = 'auto'


def _upload(client, source, remote_path, force, sensitive, plan, expected_sha256=None):
    if isinstance(source, bytes):
        digest = hashlib.sha256(source).hexdigest()
    else:
        digest = hashlib.file_digest(source, 'sha256').hexdigest()
        source.seek(0)
    if expected_sha256 is not None:
        _verify_package(digest, expected_sha256)

    with _upload_locks[hash(str(remote_path)) % len(_upload_locks)]:
        if plan is _PlanMode.AUTO:
            plan = prepare_config(client, remote_path, source, sensitive=sensitive, force=force)
        if plan is not None:
            if (plan.client is not client or plan.name != str(remote_path) or plan.digest != digest
                    or plan.sensitive != sensitive):
                raise RuntimeError('上传内容或目标与确认计划不一致')
            _replace(plan, source)
            print_info(f'已核验配置替换结果: {remote_path}')
            return
        create = check_upload_target(client, remote_path, digest, sensitive=sensitive)
        if not create and not force:
            print_info(f'远程内容一致，跳过上传: {remote_path}')
            return
        private = _stage_file(client, remote_path, sensitive)
        command = f'dd bs=256K of={shlex.quote(private)} oflag=nofollow conv=fsync,nocreat'
        _confirm_write(client, f'写入暂存文件，目标 {remote_path}，SHA256 {digest}', command)
        check_result(run_command(client, command, stdin_text=source))
        if _checksum(client, private) != digest:
            raise RuntimeError('上传摘要校验失败')
        if create:
            _publish(client, private, remote_path, digest, sensitive)
        else:
            if check_upload_target(client, remote_path, digest, sensitive=sensitive):
                raise RuntimeError('强制重传期间原目标消失')
            print_info(f'已重新传输并校验，复用相同内容: {remote_path}')
            return
    print_info(f'上传完成: {remote_path}')


def upload_file(
    client: SSHClient, local_path: str | Path, remote_path: str, *,
    force: bool = False, sensitive: bool = False, config: bool = False,
    expected_sha256: str | None = None,
) -> None:
    """安装包仅独占新建。配置文件需先预览和确认才能替换。"""
    try:
        with open(local_path, 'rb') as stream:
            if config or sensitive:
                _upload(client, stream.read(), remote_path, force, sensitive, _PlanMode.AUTO, expected_sha256)
            else:
                _upload(client, stream, remote_path, force, sensitive, None, expected_sha256)
    except (OSError, SSHException) as exc:
        raise RuntimeError(f'上传失败（{type(exc).__name__}）') from None


def upload_text(
    client: SSHClient, content: str, remote_path: str, *,
    force: bool = False, sensitive: bool = True,
    plan: _Replacement | _PlanMode | None = _PlanMode.AUTO,
) -> None:
    """配置只经 SSH 标准输入传输。"""
    try:
        _upload(client, content.encode('utf-8'), remote_path, force, sensitive, plan)
    except (OSError, SSHException, ValueError) as exc:
        raise RuntimeError(f'配置上传失败（{type(exc).__name__}）') from None


def download_and_upload(
    client: SSHClient, url: str, local_path: str | Path, remote_path: str, *,
    expected_sha256: str | None = None,
) -> None:
    digest = _download_digest(url, local_path, expected_sha256)
    if not digest:
        raise RuntimeError('本地下载失败')
    upload_file(client, local_path, remote_path, expected_sha256=digest)


def remote_download_or_upload(
    client: SSHClient, url: str, local_path: str | Path, remote_path: str,
    failure_message: str = "本地上传也失败，中止安装", *,
    wget_args: Sequence[str] = (), expected_sha256: str | None = None, manifest: str | None = None,
) -> bool:
    """远程下载最多等待 300 秒，超时或失败后本地下载并上传。"""
    if not posixpath.isabs(str(remote_path)):
        raise ValueError('下载目标必须是绝对路径')
    try:
        if manifest is not None:
            if expected_sha256 is not None:
                raise RuntimeError('不能同时指定发行清单和固定摘要')
            expected_sha256 = _release_digest(url, manifest)
        if expected_sha256 is None:
            print_warning('缺少发行方摘要，仅检查传输和适用的压缩格式，无法验证发行来源')
        else:
            _verify_package(expected_sha256)
            if not check_upload_target(client, remote_path, expected_sha256):
                print_info('远端安装包与发行方 SHA256 一致，复用已有文件')
                return True
            if _cached_package(local_path, expected_sha256):
                upload_file(client, local_path, remote_path, expected_sha256=expected_sha256)
                return True
    except (OSError, SSHException, RuntimeError) as exc:
        print_error(f'安装包预检失败：{exc if isinstance(exc, RuntimeError) else type(exc).__name__}', log_output=False)
        return False
    try:
        remote_tmp_path = _stage_file(client, remote_path, False)
    except (OSError, SSHException, RuntimeError):
        print_error('无法在下载目标目录创建私有文件')
        return False
    log_path = remote_tmp_path + ".log"
    command = shlex.join([
        "wget", "--tries=1", "--timeout=30", *wget_args, "-o", log_path,
        "-O", remote_tmp_path, "--", str(url),
    ])
    # ponytail: 不终止远程进程；输出和日志隔离，下载成功后再独占发布。
    print_info("远程下载总等待上限为 300 秒（5 分钟），超时后本地下载并上传")
    print_info(f"远程下载日志: {log_path}")
    if _sensitive.search(command):
        print_error('下载参数可能包含敏感信息，取消远程下载')
        return False
    if not confirm_yes_no(change_preview(client, '确认下载到暂存文件？', command), default=False):
        return False
    started = time.monotonic()
    try:
        _, wget_status = run_command_live(client, command, timeout_seconds=300, use_pty=False)
    except TimeoutError:
        print_warning("远程下载等待已达 300 秒（5 分钟），切换为本地下载并上传")
        print_warning(f"未终止远程 wget，它只能继续写入临时文件: {remote_tmp_path}")
    except (OSError, SSHException, RuntimeError) as exc:
        print_warning(f"远程下载异常，尝试本地下载并上传: {type(exc).__name__}")
    else:
        if wget_status == 0:
            try:
                digest = _checksum(client, remote_tmp_path)
                _verify_package(digest, expected_sha256)
                compression = _compression_to_check(remote_path, expected_sha256)
                if compression:
                    check_result(run_command(client, f'{compression} -t -- {shlex.quote(remote_tmp_path)}'))
                if check_upload_target(client, remote_path, digest):
                    _publish(client, remote_tmp_path, remote_path, digest, False)
            except (OSError, SSHException, RuntimeError) as exc:
                print_error(f"下载文件发布失败：{exc}", log_output=False)
                return False
            print_success(f"远程下载完成，耗时 {time.monotonic() - started:.1f} 秒")
            return True
        print_warning(f"远程下载失败（退出码 {wget_status}），尝试本地下载并上传")

    try:
        download_and_upload(client, url, local_path, remote_path, expected_sha256=expected_sha256)
        print_success("本地上传成功")
        return True
    except (OSError, RuntimeError) as e:
        print_error(f"{failure_message}（{e if isinstance(e, RuntimeError) else type(e).__name__}）", log_output=False)
        print_warning("返回上一级菜单\n")
        return False

def format_systemd_env_value(value: str) -> str:
    """Format one value for a systemd EnvironmentFile assignment."""
    if "\n" in value or "\r" in value:
        raise ValueError("systemd环境变量值不能包含换行符")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def upload_file_with_vars(
    client: SSHClient, local_path: str | Path, remote_path: str, variables: Mapping[str, object], *,
    force: bool = False, sensitive: bool | None = None, create_only: bool = False,
) -> None:
    template = Template(Path(local_path).read_text(encoding='utf-8'))
    if sensitive is None:
        sensitive = any(re.search(r'pass|secret|token|key|program_command', name, re.I) for name in variables)
    return upload_text(client, template.safe_substitute(variables), remote_path,
                       force=force, sensitive=sensitive, plan=None if create_only else _PlanMode.AUTO)


def compare_file_content(client: SSHClient, filepath: str | Path, remote_path: str) -> str:
    """比较本地文件和远程文件的内容差异，返回远程文件相对于本地文件多出来或缺少的内容"""
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            local_content = f.read()
        
        output, _, _ = run_command(client, f"cat {remote_path}")
        remote_content = output
        
        local_lines = [line for line in local_content.splitlines() if line.strip()]
        remote_lines = [line for line in remote_content.splitlines() if line.strip()]
        
        diff = list(difflib.unified_diff(
            local_lines, 
            remote_lines, 
            fromfile=f"local:{filepath}",
            tofile=f"remote:{remote_path}",
            lineterm=''
        ))
        
        if not diff:
            return "文件内容完全相同"
        
        result_lines = []
        for line in diff:
            if line.startswith('+++') or line.startswith('---') or line.startswith('@@'):
                continue
            elif line.startswith('+'):
                result_lines.append(f"远程文件多出: {line[1:]}")
            elif line.startswith('-'):
                result_lines.append(f"远程文件缺少: {line[1:]}")
            elif line.startswith(' '):
                continue
        
        if not result_lines:
            return "文件内容完全相同"
        
        return '\n'.join(result_lines)
        
    except FileNotFoundError:
        return f"本地文件不存在: {filepath}"
    except Exception as e:
        return f"比较文件内容时出错: {str(e)}"

def get_stable_version(url: str, prefix: str = "") -> tuple[int, str]:
    """从网页或 GitHub API 中提取最新稳定版本号。

    返回值保持历史兼容：成功返回 ``(0, version)``，失败返回 ``(1, error_message)``。
    ``prefix`` 可用于限定版本前缀，例如 ``"1.28."`` 或 ``"8.0."``。
    """
    normalized_prefix = (prefix or "").strip().lstrip("v")

    def _version_matches_prefix(version: str) -> bool:
        if not normalized_prefix:
            return True
        return version.startswith(normalized_prefix)

    def _is_prerelease(version: str) -> bool:
        return bool(re.search(r"(?:^|[._-])(alpha|beta|rc|preview|dev|nightly|snapshot)(?:[._-]?\d*)?$", version, re.I))

    def _version_key(version: str):
        version = version.strip().lstrip("v").replace("_", ".")
        version = re.sub(r"[+-].*$", "", version)

        # OpenSSH/OpenSSL 风格：9.9p2、1.1.1w
        parts = []
        for token in re.findall(r"\d+|[a-z]+", version, re.I):
            if token.isdigit():
                parts.append(int(token))
            else:
                # 字母后缀按自然顺序排序：a < b < ... < w
                parts.extend(ord(ch.lower()) - ord("a") + 1 for ch in token)
        return tuple(parts) if parts else (-1,)

    def _extract_versions(text: str) -> list[str]:
        candidates = set()
        patterns = [
            r"(?<![\w.])jdk(8u\d+-b\d+)(?![\w.])",
            r"(?<![\w.])v?(\d+\.\d+\.\d+\+\d+)(?=$|[^\w.]|\.(?:tar|tgz|zip|gz|xz|bz2)\b)",
            r"(?<![\w.])v?(\d+\.\d+\.\d+(?:p\d+)?[a-z]?)(?=$|[^\w.]|\.(?:tar|tgz|zip|gz|xz|bz2)\b)",
            r"(?<![\w.])v?(\d+\.\d+(?:p\d+)?[a-z]?)(?![\w.])",
            r"(?<![\w])v?(\d+_\d+_\d+[a-z]?)(?![\w])",
        ]
        for pattern in patterns:
            for match in re.findall(pattern, text or "", re.I):
                version = match.strip().lstrip("v").replace("_", ".")
                if _version_matches_prefix(version) and not _is_prerelease(version):
                    candidates.add(version)
        return sorted(candidates, key=_version_key, reverse=True)

    def _request(url_: str) -> requests.Response:
        headers = {"User-Agent": "AutoDeployKit/version-checker"}
        if "api.github.com" in url_:
            headers["Accept"] = "application/vnd.github+json"
            token = os.getenv("GITHUB_TOKEN")
            if token:
                headers["Authorization"] = f"Bearer {token}"

        last_error = None
        for timeout in ((3, 8), (5, 15)):
            try:
                response = requests.get(url_, headers=headers, timeout=timeout)
                if response.status_code == 403 and "api.github.com" in url_:
                    remaining = response.headers.get("X-RateLimit-Remaining")
                    reset = response.headers.get("X-RateLimit-Reset")
                    if remaining == "0" and reset:
                        wait_s = max(0, int(reset) - int(time.time()))
                        raise RuntimeError(f"GitHub API 触发限流：请在 {wait_s}s 后再试，或配置 GITHUB_TOKEN 提升额度")
                response.raise_for_status()
                return response
            except Exception as e:
                last_error = e
        raise RuntimeError(last_error)

    try:
        response = _request(url)

        if "api.github.com" in url:
            data = response.json()
            if isinstance(data, dict):
                items = data.get("items") or data.get("releases") or data.get("tags") or []
            else:
                items = data
            content = " ".join(
                str(item.get("name") or item.get("tag_name") or "")
                for item in items
                if isinstance(item, dict)
            )
        else:
            content = response.text
    except Exception as e:
        return 1, f"获取版本信息失败: {e}"

    # Nginx 官网下载页有明确的 Stable version 区块，优先使用，避免 Mainline/Legacy version 干扰。
    if "nginx.org/en/download.html" in url:
        stable_block_match = re.search(
            r"Stable\s+version(?P<block>.*?)(?:Legacy\s+versions|Source\s+Code|Pre-Built\s+Packages|$)",
            content,
            re.I | re.S,
        )
        stable_block = stable_block_match.group("block") if stable_block_match else content
        stable_versions = [
            version
            for version in _extract_versions(stable_block)
            if _version_matches_prefix(version)
        ]
        if stable_versions:
            return 0, stable_versions[0]

    if "mysql-8.0-relnotes-en/" in url:
        # 发布记录也包含内部版和未发布版；只接受日期后直接闭合的正式发布标题。
        releases = []
        today = datetime.now(timezone.utc).date()
        for version, date in re.findall(
            r"Changes\s+in\s+MySQL\s+(8\.0\.\d+)\s*\(\s*(\d{4}-\d{2}-\d{2})\s*\)",
            content, re.I,
        ):
            try:
                released = datetime.strptime(date, "%Y-%m-%d").date()
            except ValueError:
                continue
            if released <= today and _version_matches_prefix(version):
                releases.append(version)
        if not releases:
            return 1, "未找到符合版本前缀的 MySQL 8.0 已公开发布稳定版本"
        return 0, max(releases, key=_version_key)

    versions = _extract_versions(content)
    if not versions:
        prefix_tip = f"前缀为 {normalized_prefix} 的" if normalized_prefix else "可用"
        return 1, f"未找到{prefix_tip}稳定版本"

    return 0, versions[0]


def get_eol_date(software: str, version: str) -> str:
    if not version or not software:
        return "Unknown"

    url = f"https://endoflife.date/api/{software.strip().lower()}.json"
    try:
        resp = requests.get(url, timeout=15)
        resp.raise_for_status()
    except Exception as e:
        raise RuntimeError(f"Failed to fetch EOL data from endoflife.date: {e}")

    try:
        data = resp.json()
    except Exception as e:
        raise RuntimeError(f"Invalid JSON from endoflife.date: {e}")

    if not isinstance(data, list):
        raise RuntimeError("Unexpected EOL API response format")

    normalized = version.strip().lower().lstrip("v")
    candidates = []
    m = re.match(r"^(\d+\.\d+)", normalized)
    if m:
        candidates.append(m.group(1))
    m = re.match(r"^(\d+)", normalized)
    if m:
        candidates.append(m.group(1))
    candidates.append(normalized)

    best = None
    best_score = -1
    best_len = -1
    for entry in data:
        cycle = str(entry.get("cycle", "")).strip().lower()
        if not cycle:
            continue
        score = 0
        if cycle == normalized:
            score = 3
        elif normalized.startswith(cycle):
            score = 2
        elif cycle in candidates:
            score = 1

        if score > best_score or (score == best_score and len(cycle) > best_len):
            best_score = score
            best_len = len(cycle)
            best = entry

    if not best or best_score <= 0:
        return "Unknown"

    eol = best.get("eol")
    if not eol or eol is False:
        return "Unknown"

    if isinstance(eol, str):
        try:
            dt = datetime.strptime(eol, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            return "Unknown"

        now = datetime.now(timezone.utc)
        if dt <= now:
            return f"{software} {version} 的官方支持已于 {eol} 结束"
        return f"{software} {version} 的官方支持将于 {eol} 结束"

    return "Unknown"

from concurrent.futures import FIRST_EXCEPTION, Future, wait
import math
import shutil
import os
import sys
from pathlib import Path
import shlex
import threading
from typing import BinaryIO
import time

import paramiko


from utils.choice import confirm_yes_no

_trust_lock = threading.Lock()


class _ConfirmHostKey(paramiko.MissingHostKeyPolicy):
    def __init__(self, path):
        self.path = path

    def missing_host_key(self, client, hostname, key):
        with _trust_lock:
            known = paramiko.HostKeys()
            try:
                known.load(str(self.path))
            except FileNotFoundError:
                pass
            if hostname in known:
                if not known.check(hostname, key):
                    raise paramiko.BadHostKeyException(hostname, key, next(iter(known[hostname].values())))
                return
            prompt = f"未知 SSH 主机 {hostname}，{key.get_name()} 指纹 {key.fingerprint}。已独立核对并信任？"
            if not (sys.stdin.isatty() and sys.stdout.isatty() and confirm_yes_no(prompt, False, input)):
                raise paramiko.SSHException("主机身份未确认")
            self.path.parent.mkdir(mode=0o700, exist_ok=True)
            fd = os.open(self.path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
            with os.fdopen(fd, 'a', encoding='utf-8', newline='\n') as stream:
                stream.write(f"\n{hostname} {key.get_name()} {key.get_base64()}\n")


def _port(value):
    if not str(value).isascii() or not str(value).isdigit() or not 1 <= int(value) <= 65535:
        raise ValueError("SSH 端口必须为 1–65535 的整数")
    return int(value)


def _validate_address(host):
    if not isinstance(host, str) or not host or not all(c.isalnum() or c in '.-_:%' for c in host):
        raise ValueError("SSH 地址无效")


def _connect_with_auth(client, hostname, username, password=None, key_file=None, port=22, sock=None):
    """Helper to connect using either password or key file."""
    path = (Path.home() / '.ssh' / 'known_hosts').resolve()
    if path.is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("known_hosts 必须位于项目外")
    try:
        client.load_system_host_keys(str(path))
    except FileNotFoundError:
        pass
    client.set_missing_host_key_policy(_ConfirmHostKey(path))
    connect_kwargs = dict(hostname=hostname, username=username, port=port, sock=sock,
                          timeout=15, banner_timeout=20, auth_timeout=30)

    if key_file:
        connect_kwargs["pkey"] = _load_private_key(key_file)
    else:
        connect_kwargs["password"] = password

    client.connect(**connect_kwargs)


def _load_private_key(key_file):
    """Try loading different key types (ed25519/ecdsa/rsa/dss)."""
    loaders = (
        paramiko.Ed25519Key,
        paramiko.ECDSAKey,
        paramiko.RSAKey,
    )
    for loader in loaders:
        try:
            return loader.from_private_key_file(key_file)
        except paramiko.SSHException:
            continue
    return paramiko.DSSKey.from_private_key_file(key_file)


def ssh_connect(
    host: str,
    user: str,
    password: str | None = None,
    key_file: str | Path | None = None,
    port: str | int = 22,
    proxy: str | None = None,
    proxy_user: str | None = None,
    proxy_password: str | None = None,
    proxy_keyfile: str | Path | None = None,
    proxy_port: str | int | None = 22,
) -> paramiko.SSHClient:
    _validate_address(host)
    port = _port(port)
    if proxy:
        _validate_address(proxy)
        proxy_port = _port(22 if proxy_port is None else proxy_port)
        if (proxy_user is not None and not proxy_user.strip()) or not (
            proxy_password or (proxy_keyfile and os.fspath(proxy_keyfile).strip()) or proxy_user
        ):
            raise ValueError("跳板机缺少有效用户或认证配置")
    elif proxy_user or proxy_password or proxy_keyfile or proxy_port not in (None, 22, '22'):
        raise ValueError("缺少跳板机地址")

    client = paramiko.SSHClient()
    try:
        tunnel = None
        if proxy:
            # Store the proxy immediately so failures at any later stage close it.
            proxy_client = paramiko.SSHClient()
            client._proxy_client = proxy_client  # noqa: SLF001

            _connect_with_auth(
                proxy_client,
                hostname=proxy,
                username=proxy_user or user,
                password=proxy_password,
                key_file=proxy_keyfile,
                port=proxy_port,
            )

            transport = proxy_client.get_transport()
            if not transport:
                raise RuntimeError("代理连接建立失败，无法获取 transport")

            tunnel = transport.open_channel(
                kind="direct-tcpip",
                dest_addr=(host, port),
                src_addr=("127.0.0.1", 0),
                timeout=15,
            )
            if tunnel is None:
                raise RuntimeError("跳板机通道未建立")
            client._proxy_channel = tunnel

        _connect_with_auth(client, hostname=host, username=user, password=password,
                           key_file=key_file, port=port, sock=tunnel)

        client._login_user = user  # noqa: SLF001
        client._target_label = f"{host}:{port}"
        return client
    except BaseException:
        close_ssh_client(client)
        raise


def close_ssh_client(client: paramiko.SSHClient | None) -> None:
    """关闭目标连接及其代理连接（如有）"""
    proxy_client = getattr(client, "_proxy_client", None)

    def _close_one(ssh_client):
        if not ssh_client:
            return
        try:
            transport = ssh_client.get_transport()
        except Exception:
            transport = None

        if transport:
            try:
                transport.close()
            except Exception:
                pass

        try:
            ssh_client.close()
        except Exception:
            pass

    try:
        _close_one(client)
    finally:
        channel = getattr(client, '_proxy_channel', None)
        if channel is not None:
            try:
                channel.close()
            except Exception:
                pass
        if proxy_client:
            _close_one(proxy_client)


def _deadline(timeout_seconds):
    seconds = 3600 if timeout_seconds is None else timeout_seconds
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("命令超时必须为有限正数")
    return time.monotonic() + seconds


def _remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("远程命令等待超时")
    return seconds


def _background(func, *args):
    result = Future()

    def execute():
        try:
            result.set_result(func(*args))
        except BaseException as exc:
            result.set_exception(exc)

    threading.Thread(target=execute, daemon=True).start()
    return result


def run_command(
    client: paramiko.SSHClient,
    command: str,
    strip_output: bool = True,
    *,
    elevate: bool = True,
    stdin_text: str | bytes | BinaryIO | None = None,
    timeout_seconds: float | None = None,
) -> tuple[str, str, int]:
    """默认最多等待一小时。超时关闭本次通道，远端进程可能仍在运行。"""
    deadline = _deadline(timeout_seconds)
    full_command = _build_remote_command(client, command, elevate=elevate)

    def execute(stdin, stdout, stderr):
        out = _background(stdout.read)
        err = _background(stderr.read)
        if hasattr(stdin_text, 'read'):
            shutil.copyfileobj(stdin_text, stdin, length=256 * 1024)
            stdin.flush()
        elif isinstance(stdin_text, bytes):
            stdin.write(stdin_text)
            stdin.flush()
        elif stdin_text is not None:
            stdin.write(stdin_text.encode('utf-8'))
            stdin.flush()
        stdin.channel.shutdown_write()
        finished, pending = wait((out, err), timeout=_remaining(deadline), return_when=FIRST_EXCEPTION)
        for stream in finished:
            stream.result()
        if pending:
            raise TimeoutError('远程命令输出读取超时')
        output = out.result().decode(errors='replace')
        error = err.result().decode(errors='replace').strip()
        status = stdout.channel.recv_exit_status()
        return output.strip() if strip_output else output, error, status

    channel = None
    try:
        # Paramiko 的命令确认与退出码等待不受 socket 超时约束，先取得通道以便关闭。
        if isinstance(client, paramiko.SSHClient):
            transport = client.get_transport()
            if transport is None:
                raise RuntimeError('SSH transport 不可用')
            channel = transport.open_session(timeout=_remaining(deadline))
            channel.settimeout(_remaining(deadline))
            _background(channel.exec_command, full_command).result(_remaining(deadline))
            streams = (channel.makefile_stdin('wb'), channel.makefile('rb'), channel.makefile_stderr('rb'))
        else:
            # 兼容只实现 exec_command 的客户端。
            opening = _background(lambda: client.exec_command(full_command, timeout=_remaining(deadline)))
            try:
                streams = opening.result(_remaining(deadline))
            except TimeoutError:
                def close_late(future):
                    if future.exception() is None:
                        future.result()[1].channel.close()

                opening.add_done_callback(close_late)
                raise
            channel = streams[1].channel
        return _background(execute, *streams).result(_remaining(deadline))
    except TimeoutError as exc:
        raise TimeoutError('远程命令等待超时') from exc
    finally:
        if channel is not None:
            channel.close()


def run_command_live(
    client: paramiko.SSHClient,
    command: str,
    timeout_seconds: float | None = None,
    *,
    use_pty: bool = True,
    elevate: bool = True,
) -> tuple[str, int]:
    """执行远程命令；可不提权；等待超时不发送终止信号。"""
    deadline = _deadline(timeout_seconds)
    full_command = _build_remote_command(client, command, elevate=elevate)
    print("\n>> 正在远程执行命令\n")

    transport = client.get_transport()
    if transport is None:
        raise RuntimeError("SSH transport 不可用")
    channel = transport.open_session(timeout=_remaining(deadline))
    try:
        channel.settimeout(_remaining(deadline))
        channel.set_combine_stderr(True)
        if use_pty:
            _background(channel.get_pty).result(_remaining(deadline))
        _background(channel.exec_command, full_command).result(_remaining(deadline))
        output = ""
        while True:
            _remaining(deadline)
            if channel.recv_ready():
                data = channel.recv(4096).decode("utf-8", errors="ignore")
                output += data
                print(data, end="")
                continue
            if channel.exit_status_ready() and not channel.recv_ready():
                return output, channel.recv_exit_status()
            time.sleep(min(0.1, _remaining(deadline)))
    finally:
        channel.close()


def _build_remote_command(client, command, *, elevate=True):
    """默认根据登录用户提权；不提权时不依赖 profile、bash 或 su。"""
    if not elevate:
        return command
    login_user = getattr(client, "_login_user", None)
    if isinstance(login_user, str) and login_user.strip().lower() != "root":
        return f"sudo -n -- bash -c {shlex.quote(command)}"
    return command


def change_preview(client: paramiko.SSHClient, description: str, *commands: str) -> str:
    """供交互确认使用，命令参数须已排除凭据。"""
    target = getattr(client, '_target_label', None) or '当前连接'
    return '\n'.join([f'{target}：{description}', *(_build_remote_command(client, cmd) for cmd in commands)])


def check_result[T: (tuple[str, int], tuple[str, str, int])](
    result: T, expected: tuple[int, ...] = (0,)
) -> T:
    """按允许退出码检查普通或实时命令，保留原元组。"""
    if result[-1] not in expected:
        raise RuntimeError(f"远程命令执行失败（退出码 {result[-1]}）")
    return result

from concurrent.futures import FIRST_EXCEPTION, Future, wait
import math
import shlex
import threading
import time

import paramiko


def _as_int(value, default=22):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _connect_with_auth(client, hostname, username, password=None, key_file=None, port=22, **kwargs):
    """Helper to connect using either password or key file."""
    connect_kwargs = {"hostname": hostname, "username": username, "port": _as_int(port)}
    connect_kwargs.update(kwargs)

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
        paramiko.DSSKey,
    )
    last_exc = None
    for loader in loaders:
        try:
            return loader.from_private_key_file(key_file)
        except (OSError, paramiko.SSHException) as exc:
            last_exc = exc
            continue

    # If nothing worked, bubble up the last error to aid debugging.
    if last_exc:
        raise last_exc
    raise paramiko.SSHException("Unable to load private key: unknown error")


def ssh_connect(
    host,
    user,
    password=None,
    key_file=None,
    port=22,
    proxy=None,
    proxy_user=None,
    proxy_password=None,
    proxy_keyfile=None,
    proxy_port=22,
):
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    # 只有同时提供代理地址和至少一种认证方式时才走代理隧道
    use_proxy = proxy and (proxy_password or proxy_keyfile or proxy_user)

    try:
        if use_proxy:
            # Store the proxy immediately so failures at any later stage close it.
            proxy_client = paramiko.SSHClient()
            client._proxy_client = proxy_client  # noqa: SLF001
            proxy_client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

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
                dest_addr=(host, _as_int(port)),
                src_addr=("127.0.0.1", 0),
            )

            _connect_with_auth(
                client,
                hostname=host,
                username=user,
                password=password,
                key_file=key_file,
                port=port,
                sock=tunnel,
            )
        else:
            _connect_with_auth(
                client,
                hostname=host,
                username=user,
                password=password,
                key_file=key_file,
                port=port,
            )

        client._login_user = user  # noqa: SLF001
        return client
    except Exception:
        close_ssh_client(client)
        raise


def close_ssh_client(client):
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


def run_command(client, command, strip_output=True, *, elevate=True, stdin_text=None, timeout_seconds=None):
    """默认最多等待一小时。超时关闭本次通道，远端进程可能仍在运行。"""
    deadline = _deadline(timeout_seconds)
    full_command = _build_remote_command(client, command, elevate=elevate)

    def execute(stdin, stdout, stderr):
        out = _background(stdout.read)
        err = _background(stderr.read)
        if stdin_text is not None:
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


def run_command_live(client, command, timeout_seconds=None, *, use_pty=True, elevate=True):
    """执行远程命令；可不提权；等待超时不发送终止信号。"""
    deadline = _deadline(timeout_seconds)
    full_command = _build_remote_command(client, command, elevate=elevate)
    print(f"\n>> 正在远程执行: {command}\n")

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
    base_command = f"source /etc/profile; {command}"
    login_user = getattr(client, "_login_user", None)
    if isinstance(login_user, str) and login_user.strip().lower() != "root":
        root_command = f"bash -lc {shlex.quote(base_command)}"
        return f"sudo su - root -c {shlex.quote(root_command)}"
    return base_command

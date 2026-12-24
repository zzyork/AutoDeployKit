import os
import shlex
from collections.abc import Callable

from paramiko import SSHClient

from utils.software_check import verify_version
from utils.ssh_utils import check_result


def require_amd64(result: tuple[str, str, int]) -> None:
    arch = check_result(result)[0].strip()
    if arch not in ('x86_64', 'amd64'):
        raise RuntimeError(f'监控安装包仅支持 amd64，目标架构：{arch or "未知"}')


def exporter_package(
    repository: str, version: str, archive: str, install_dir: str
) -> tuple[str, str, str, tuple[str, str]]:
    """生成下载路径和解压命令，供安装流程预览和逐步执行。"""
    url = f'https://github.com/{repository}/releases/download/v{version}/{archive}'
    remote = f'/usr/local/src/{archive}'
    directory = shlex.quote(install_dir)
    commands = (
        f'mkdir -m 755 -- {directory}',
        f'tar --no-same-owner --strip-components=1 -xzf {shlex.quote(remote)} -C {directory}',
    )
    return url, os.path.join('packages', archive), remote, commands


def unpack_exporter(
    client: SSHClient,
    commands: tuple[str, str],
    binary: str,
    version: str,
    run_live: Callable[[SSHClient, str], tuple[str, int]],
    run: Callable[[SSHClient, str], tuple[str, str, int]],
) -> None:
    for command in commands:
        check_result(run_live(client, command))
    out, err, _ = check_result(run(client, f'{shlex.quote(binary)} --version'))
    verify_version(out or err, version)


def check_start_port(port: str | int, result: tuple[str, str, int]) -> None:
    if check_result(result)[0].strip():
        raise RuntimeError(f'启动前端口 {port} 已被占用')

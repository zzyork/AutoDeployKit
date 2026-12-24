"""Elasticsearch 7 单节点安装；所有远端操作逐条经过 SSH 组件。"""

import ipaddress
import json
import posixpath
import re
import shlex
import time
import uuid

import requests

from utils.choice import confirm_yes_no, menu_choice
from utils.file_utils import get_stable_version
from utils.output import print_error, print_info, print_success, print_warning
from utils.ssh_utils import run_command, run_command_live
from utils.software_check import verify_enabled, verify_unit

RELEASE_NOTES = "https://www.elastic.co/guide/en/elasticsearch/reference/7.17/es-release-notes.html"
ARTIFACTS = "https://artifacts.elastic.co/downloads/elasticsearch"
SERVICE = "/etc/systemd/system/elasticsearch.service"
SYSCTL = "/etc/sysctl.d/99-autodeploykit-elasticsearch.conf"
MARKER = "# AutoDeployKit Elasticsearch 7 single-node"
RESERVED_PATHS = {
    "/",
    "/usr",
    "/usr/local",
    "/opt",
    "/data",
    "/var",
    "/var/lib",
    "/var/log",
    "/srv",
    "/home",
    "/root",
    "/tmp",
    "/etc",
    "/bin",
    "/sbin",
    "/lib",
    "/lib64",
}


def _read(client, command, *, missing_ok=False):
    out, err, status = run_command(client, command)
    if status and not (missing_ok and status == 1):
        raise RuntimeError(f"命令失败（{status}）：{command}\n{err or out}")
    return out, status


def _change(client, command):
    _, status = run_command_live(client, command, timeout_seconds=300, use_pty=False)
    if status:
        raise RuntimeError(f"命令失败（{status}）：{command}")


def _write(client, path, content):
    # ponytail: 配置体积很小，使用单条 printf 写入，避免绕过 SSH 组件进行 SFTP。
    _change(client, f"printf '%s' {shlex.quote(content)} > {shlex.quote(path)}")


def _version(value):
    if not re.fullmatch(r"7\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)", value):
        raise ValueError("请输入完整 ES 7 正式版本号，例如 7.17.14；不支持预发布版本")
    return value


def _path(value):
    if (
        not re.fullmatch(r"/[A-Za-z0-9_./-]+", value)
        or posixpath.normpath(value) != value
        or value in RESERVED_PATHS
        or value.startswith(
            ("/etc/", "/proc/", "/sys/", "/dev/", "/boot/", "/run/", "/tmp/", "/var/tmp/")
        )
    ):
        raise ValueError(
            "目录须为规范绝对路径，仅支持英文、数字、下划线、点、横线和斜线，且不能是系统目录"
        )
    return value


def _name(value):
    if not re.fullmatch(r"[\w.-]+", value) or value in (".", ".."):
        raise ValueError("名称仅支持文字、数字、下划线、点和横线，不能是 . 或 ..")
    return value


def _port(value):
    if not value.isascii() or not value.isdigit() or not 1 <= int(value) <= 65535:
        raise ValueError("端口必须是 1–65535 的整数")
    return int(value)


def _heap(value, total_mib, available_mib):
    match = re.fullmatch(r"([1-9]\d*)([mg])", value.lower())
    if not match:
        raise ValueError("堆内存格式应为 512m、1g 等整数容量")
    mib = int(match[1]) * (1024 if match[2] == "g" else 1)
    if mib < 256 or mib > min(total_mib // 2, available_mib, 31 * 1024):
        raise ValueError("堆内存至少 256 MiB，不能超过总内存一半、当前可用内存或 31 GiB")
    return value.lower()


def _ask(label, default, validator):
    while True:
        value = input(f"{label} [{default}]：").strip() or str(default)
        try:
            return validator(value)
        except ValueError as exc:
            print_warning(str(exc))


def _checksum(version):
    filename = f"elasticsearch-{_version(version)}-linux-x86_64.tar.gz"
    url = f"{ARTIFACTS}/{filename}"
    # 校验文件在本地通过 HTTPS 获取，不依赖目标服务器自行提供的摘要。
    response = requests.get(url + ".sha512", timeout=(5, 30))
    response.raise_for_status()
    match = re.fullmatch(r"([a-fA-F0-9]{128})(?:\s+\*?([^\r\n]+))?\s*", response.text.strip())
    if not match or (match[2] and match[2] != filename):
        raise ValueError("官方 SHA-512 校验文件格式或文件名不匹配")
    return url, match[1].lower()


def _environment(client):
    for command in (
        "uname",
        "hostname",
        "cat",
        "ps",
        "systemctl",
        "systemd-analyze",
        "sysctl",
        "getent",
        "id",
        "ip",
        "ss",
        "tar",
        "wget",
        "sha512sum",
        "readlink",
        "df",
        "printf",
        "mkdir",
        "chown",
        "chmod",
        "groupadd",
        "useradd",
        "runuser",
        "curl",
        "env",
        "journalctl",
        "tail",
    ):
        _read(client, "command -v " + command)
    system, _ = _read(client, "uname -s")
    arch, _ = _read(client, "uname -m")
    if system != "Linux" or arch != "x86_64":
        raise ValueError("首版仅支持 Linux x86_64 的 ES 7 tar.gz 安装")
    _read(client, "test -d /run/systemd/system")
    who, _ = _read(client, "id -u")
    if who != "0":
        raise ValueError("需要 root 或可经项目 SSH 组件提权的权限")
    os_info, _ = _read(client, "cat /etc/os-release")
    print_info(os_info)
    mem, _ = _read(client, "cat /proc/meminfo")
    fields = dict(re.findall(r"^(MemTotal|MemAvailable):\s+(\d+) kB$", mem, re.M))
    if len(fields) != 2:
        raise ValueError("无法读取物理内存和可用内存")
    total, available = int(fields["MemTotal"]) // 1024, int(fields["MemAvailable"]) // 1024
    if min(total // 2, available // 4) < 256:
        raise ValueError("内存不足，无法为 Elasticsearch 和系统预留基本运行空间")
    hostname, _ = _read(client, "hostname")
    ips, _ = _read(client, "ip -o -4 address show")
    addresses = [
        value
        for value in re.findall(r"\binet\s+([0-9.]+)/\d+", ips)
        if not ipaddress.ip_address(value).is_loopback
    ]
    maps, _ = _read(client, "sysctl -n vm.max_map_count")
    swap, _ = _read(client, "cat /proc/swaps")
    print_info(f"物理内存 {total} MiB，可用 {available} MiB；vm.max_map_count={maps}")
    if len(swap.splitlines()) > 1:
        print_warning("检测到启用的 Swap，建议评估换页影响；本功能不会自动关闭 Swap")
    print_warning("支持范围为 tar.gz/systemd 部署；系统与所选 ES 版本的官方兼容性需在部署前核对")
    return {"total": total, "available": available, "hostname": hostname, "addresses": addresses}


def _collect(client, version, env, previous=None):
    values = dict(previous or {})

    def heap_value(value):
        return _heap(value, env["total"], env["available"])

    defaults = {
        "install": f"/usr/local/elasticsearch{version}",
        "data": "/data/elasticsearch/data",
        "logs": "/data/elasticsearch/logs",
        "cluster": "elasticsearch",
        "node": env["hostname"],
        "port": 9200,
        "heap": f"{min(1024, env['total'] // 2, env['available'] // 4)}m",
    }
    for key, label in (
        ("install", "安装目录"),
        ("data", "数据目录"),
        ("logs", "日志目录"),
        ("cluster", "集群名称"),
        ("node", "节点名称"),
        ("port", "HTTP 端口"),
        ("heap", "JVM 堆内存"),
    ):
        validator = _path if key in ("install", "data", "logs") else _name
        if key == "port":
            validator = _port
        elif key == "heap":
            validator = heap_value
        values[key] = _ask(label, values.get(key, defaults[key]), validator)
    print_info("访问范围：1. 仅本机（默认）  2. 指定本机 IPv4  3. 所有 IPv4 网卡")
    previous_host = values.get("host", "127.0.0.1")
    default_scope = (
        "1" if previous_host == "127.0.0.1" else "3" if previous_host == "0.0.0.0" else "2"
    )
    choice = menu_choice("请选择：", ["1", "2", "3"], default=default_scope)
    if not choice:
        return None
    values["host"] = "127.0.0.1"
    if choice == "2":
        if not env["addresses"]:
            raise ValueError("未找到可供选择的本机 IPv4 地址")
        print_info("本机 IPv4：" + ", ".join(env["addresses"]))

        def local_ip(value):
            if value not in env["addresses"]:
                raise ValueError("请选择目标主机实际拥有的非回环 IPv4 地址")
            return value

        values["host"] = _ask(
            "HTTP 监听 IP",
            previous_host if previous_host in env["addresses"] else env["addresses"][0],
            local_ip,
        )
    elif choice == "3":
        values["host"] = "0.0.0.0"
    if choice != "1":
        print_warning(
            "此模式不启用 ES 认证或 TLS，仅限已通过网络策略限制访问的受控内网；传输接口仍仅监听回环地址。"
        )
        if not confirm_yes_no("确认已限制访问来源并接受无认证的 HTTP 内网访问？", default=False):
            raise ValueError("取消外部 HTTP 访问安装")
    values["start"] = confirm_yes_no("安装后是否立即启动？", default=False)
    values["enable"] = confirm_yes_no("是否配置开机自启？", default=False)
    _validate_paths(values)
    return values


def _validate_paths(values):
    paths = [_path(values[k]) for k in ("install", "data", "logs")]
    for i, path in enumerate(paths):
        for other in paths[i + 1 :]:
            if path == other or path.startswith(other + "/") or other.startswith(path + "/"):
                raise ValueError("安装、数据、日志目录必须互不包含且不能相同")
    if values["port"] == 9300:
        raise ValueError("HTTP 端口不能与传输端口 9300 相同")


def _exists(client, path):
    # -L 也识别悬空符号链接；父目录的链接由 readlink 检查。
    _, status = _read(client, "test -e " + shlex.quote(path), missing_ok=True)
    if status == 0:
        return True
    _, status = _read(client, "test -L " + shlex.quote(path), missing_ok=True)
    return status == 0


def _preflight(client, values):
    _validate_paths(values)
    for path in (SERVICE, SYSCTL, *(values[k] for k in ("install", "data", "logs"))):
        canonical, _ = _read(client, "readlink -m -- " + shlex.quote(path))
        if canonical != path:
            raise ValueError(f"路径包含符号链接或非规范路径：{path}")
        if _exists(client, path):
            raise ValueError(f"目标路径已存在，保留现场并中止新装：{path}")
    fragment, _ = _read(client, "systemctl show elasticsearch.service --property=FragmentPath")
    fragment = next(
        (
            line.partition("=")[2]
            for line in fragment.splitlines()
            if line.startswith("FragmentPath=")
        ),
        "",
    )
    if fragment:
        raise ValueError(f"已有 Elasticsearch 服务：{fragment}")
    sockets, _ = _read(client, "ss -H -ltn")
    for line in sockets.splitlines():
        fields = line.split()
        if len(fields) >= 4 and fields[3].rsplit(":", 1)[-1] in {str(values["port"]), "9300"}:
            raise ValueError("HTTP 或传输端口已占用：" + line)
    processes, _ = _read(client, "ps -eo args")
    if any("org.elasticsearch.bootstrap.Elasticsearch" in line for line in processes.splitlines()):
        raise ValueError("发现正在运行的 Elasticsearch，不能继续新装")
    for key in ("install", "data", "logs"):
        parent = posixpath.dirname(values[key])
        while not _exists(client, parent):
            parent = posixpath.dirname(parent)
        free, _ = _read(client, "df -B1 --output=avail -- " + shlex.quote(parent))
        if int(free.splitlines()[-1]) < 2 * 1024**3:
            raise ValueError(f"{parent} 可用磁盘不足 2 GiB；实际数据容量仍需另行规划")
    for database in ("passwd", "group"):
        out, err, status = run_command(client, f"getent {database} es")
        if status not in (0, 2):
            raise RuntimeError(err or f"检查 es {database} 失败")
        if status == 0:
            fields = out.split(":")
            if len(fields) < 4 or not fields[2].isdigit() or int(fields[2]) == 0:
                raise ValueError("现有 es 用户或组身份不安全")
            if database == "passwd":
                groups, _ = _read(client, "id -gn es")
                if groups != "es":
                    raise ValueError("现有 es 用户的主组不是 es，不自动修改账号")


def _render(values):
    config = (
        MARKER
        + "\n"
        + "\n".join(
            f"{key}: {json.dumps(value, ensure_ascii=False)}"
            for key, value in (
                ("cluster.name", values["cluster"]),
                ("node.name", values["node"]),
                ("path.data", values["data"]),
                ("path.logs", values["logs"]),
                ("discovery.type", "single-node"),
                ("network.host", "127.0.0.1"),
                ("http.host", values["host"]),
                ("http.port", values["port"]),
                ("transport.port", 9300),
                ("xpack.security.enabled", False),
            )
        )
        + "\n"
    )
    heap = f"-Xms{values['heap']}\n-Xmx{values['heap']}\n"
    unit = f"""{MARKER}
[Unit]
Description=Elasticsearch 7 single-node
After=network.target

[Service]
Type=simple
User=es
Group=es
WorkingDirectory={values["install"]}
Environment="ES_JAVA_HOME={values["install"]}/jdk"
Environment="JAVA_HOME={values["install"]}/jdk"
Environment="ES_PATH_CONF={values["install"]}/config"
Environment="ES_JAVA_OPTS="
ExecStart={values["install"]}/bin/elasticsearch
LimitNOFILE=65535
LimitNPROC=4096
UMask=0027
Restart=no
PrivateTmp=true

[Install]
WantedBy=multi-user.target
"""
    return config, heap, unit


def _parents(client, path):
    """仅为新建父目录设置可遍历权限，不改变已有目录。"""
    missing = []
    parent = posixpath.dirname(path)
    while not _exists(client, parent):
        missing.append(parent)
        parent = posixpath.dirname(parent)
    for parent in reversed(missing):
        _change(client, "mkdir -m 755 -- " + shlex.quote(parent))


def _jvm_options(original, values, *, legacy):
    # path.logs 不控制 JVM 自己的 GC/崩溃日志，必须单独重定位到可写目录。
    original = original.replace("logs/gc.log", values["logs"] + "/gc.log")
    original = original.replace("logs/hs_err_pid%p.log", values["logs"] + "/hs_err_pid%p.log")
    for flag, value in (
        ("HeapDumpPath", values["logs"]),
        ("ErrorFile", values["logs"] + "/hs_err_pid%p.log"),
    ):
        pattern = r"(?m)^((?:\d+(?:-\d*)?:)?-XX:" + flag + r"=)[^\r\n]*$"
        original, count = re.subn(
            pattern, lambda match, replacement=value: match[1] + replacement, original
        )
        if not count:
            original = original.rstrip() + f"\n-XX:{flag}={value}\n"
    if legacy:
        for flag in ("Xms", "Xmx"):
            original, count = re.subn(
                r"(?m)^-" + flag + r"[^\r\n]*$", "-" + flag + values["heap"], original
            )
            if count != 1:
                raise ValueError("旧版本 JVM 配置格式不符合预期，保留现场并中止")
    return original.rstrip() + "\n"


def _install(client, version, values, url, digest):
    _preflight(client, values)
    archive = f"/usr/local/src/elasticsearch-{version}-{uuid.uuid4().hex}.tar.gz"
    print_info("下载并校验安装包；失败时保留文件，不自动清理")
    _change(client, "mkdir -p /usr/local/src")
    _change(client, shlex.join(["wget", "--tries=1", "--timeout=30", "-O", archive, "--", url]))
    actual, _ = _read(client, "sha512sum -- " + shlex.quote(archive))
    if actual.split()[0].lower() != digest:
        raise ValueError("安装包 SHA-512 校验失败，中止安装")
    members, _ = _read(client, "tar -tzf " + shlex.quote(archive))
    root = f"elasticsearch-{version}/"
    if not members or any(
        not p.startswith(root) or ".." in p.split("/") for p in members.splitlines()
    ):
        raise ValueError("安装包目录结构不符合预期")
    for database, command in (
        ("group", "groupadd -r es"),
        ("passwd", "useradd -r -M -g es -s /sbin/nologin es"),
    ):
        _, _, status = run_command(client, f"getent {database} es")
        if status == 2:
            _change(client, command)
        elif status:
            raise RuntimeError(f"创建账号前检查 {database} 失败")
    # 下载可能耗时，写入部署路径之前重新检查冲突。
    _preflight(client, values)
    _parents(client, values["install"])
    _change(client, "mkdir -- " + shlex.quote(values["install"]))
    _change(
        client,
        shlex.join(
            [
                "tar",
                "-xzf",
                archive,
                "--strip-components=1",
                "--no-same-owner",
                "--no-same-permissions",
                "-C",
                values["install"],
            ]
        ),
    )
    _read(client, "test -x " + shlex.quote(values["install"] + "/jdk/bin/java"))
    for key in ("data", "logs"):
        _parents(client, values[key])
        _change(client, "mkdir -m 750 -- " + shlex.quote(values[key]))
        _change(client, "chown es:es -- " + shlex.quote(values[key]))
    config, heap, unit = _render(values)
    _write(client, values["install"] + "/config/elasticsearch.yml", config)
    jvm_dir = values["install"] + "/config/jvm.options.d"
    _, status = _read(client, "test -d " + shlex.quote(jvm_dir), missing_ok=True)
    jvm_path = values["install"] + "/config/jvm.options"
    original, _ = _read(client, "cat " + shlex.quote(jvm_path))
    _write(client, jvm_path, _jvm_options(original, values, legacy=status != 0))
    if status == 0:
        _write(client, jvm_dir + "/heap.options", heap)
    _change(client, "chown -R root:es -- " + shlex.quote(values["install"]))
    _change(client, "chmod -R u=rwX,g=rX,o= -- " + shlex.quote(values["install"]))
    _change(client, "chown -R es:es -- " + shlex.quote(values["install"] + "/config"))
    for path in (values["install"], values["data"], values["logs"]):
        _read(client, "runuser -u es -- test -x " + shlex.quote(path))
    for path in (values["data"], values["logs"]):
        _read(client, "runuser -u es -- test -w " + shlex.quote(path))
    _read(
        client, "runuser -u es -- test -x " + shlex.quote(values["install"] + "/bin/elasticsearch")
    )
    _read(client, "runuser -u es -- test -x " + shlex.quote(values["install"] + "/jdk/bin/java"))
    binary_version, _ = _read(
        client,
        shlex.join(
            [
                "runuser",
                "-u",
                "es",
                "--",
                "env",
                "ES_JAVA_HOME=" + values["install"] + "/jdk",
                "JAVA_HOME=" + values["install"] + "/jdk",
                "ES_PATH_CONF=" + values["install"] + "/config",
                "ES_JAVA_OPTS=",
                values["install"] + "/bin/elasticsearch",
                "--version",
            ]
        ),
    )
    if not re.search(r"\bVersion:\s+" + re.escape(version) + r"(?=,|\s|$)", binary_version):
        raise ValueError("安装后二进制版本不匹配：" + binary_version)
    maps, _ = _read(client, "sysctl -n vm.max_map_count")
    if int(maps) < 262144:
        _write(client, SYSCTL, "vm.max_map_count = 262144\n")
        _change(client, "sysctl -p " + SYSCTL)
    maps, _ = _read(client, "sysctl -n vm.max_map_count")
    if int(maps) < 262144:
        raise ValueError("vm.max_map_count 未达到 262144")
    _write(client, SERVICE, unit)
    _read(client, "systemd-analyze verify " + SERVICE)
    _change(client, "systemctl daemon-reload")
    actual_unit, _ = _read(client, "cat " + SERVICE)
    if actual_unit.strip() != unit.strip():
        raise RuntimeError('Elasticsearch 服务配置回读不一致')
    verify_unit(client, 'elasticsearch')
    print_success("安装文件与服务配置已写入")
    if values["start"] or values["enable"]:
        print_info(f"即将执行：启动={values['start']}，开机自启={values['enable']}")
        if not confirm_yes_no("确认执行以上服务操作？", default=False):
            print_warning("已完成安装，未执行启动或开机自启")
            return
        if values["enable"]:
            _change(client, "systemctl enable elasticsearch.service")
            verify_enabled(client, 'elasticsearch.service')
        if values["start"]:
            _change(client, "systemctl start elasticsearch.service")
            _wait_ready(client, version, values)


def install_elasticsearch(client, *, latest=False):
    """两种版本入口共享安装、预览和失败处理。"""
    try:
        if latest:
            status, info = get_stable_version(RELEASE_NOTES, "7.")
            if status:
                raise ValueError(info + "；可返回后选择安装指定版本")
            version = _version(info)
            print_info("官方 ES 7 最新正式版本：" + version)
        else:
            version = _ask("ES 7 完整版本号", "7.17.14", _version)
        print_warning(
            "ES 7 属于历史版本系列；最高正式版本不等于仍在维护，请评估所选版本的维护和兼容状态。"
        )
        url, digest = _checksum(version)
        env = _environment(client)
        values = None
        while True:
            values = _collect(client, version, env, values)
            if values is None:
                return
            _preflight(client, values)
            config, heap, unit = _render(values)
            print_info(f"版本：{version}\n下载：{url}\nSHA-512：{digest}")
            print_info(
                "elasticsearch.yml：\n" + config + "\nJVM：\n" + heap + "\nsystemd：\n" + unit
            )
            print_info(
                "将创建 es 系统账号（不存在时）、安装/数据/日志目录及服务文件；必要时将 vm.max_map_count 调高到 262144。"
            )
            print_info("JVM GC 日志、崩溃日志及堆转储将写入日志目录：" + values["logs"])
            print_info(
                f"安装后启动：{values['start']}；开机自启：{values['enable']}。不修改防火墙、SELinux 或全局 limits。"
            )
            choice = menu_choice(
                "1. 确认安装  2. 修改参数  0. 取消：", ["1", "2", "0"], default="0"
            )
            if choice == "0":
                return
            if choice == "1":
                break
        _install(client, version, values, url, digest)
    except (ValueError, RuntimeError, OSError, requests.RequestException, TimeoutError) as exc:
        print_error(f"Elasticsearch 安装中止：{exc}")
        print_warning("已完成的修改会保留；不会自动删除、停止、覆盖已有安装或回滚。")
        return False


def _health(client, values, expected=None):
    address = "127.0.0.1" if values["host"] == "0.0.0.0" else values["host"]
    base = f"http://{address}:{values['port']}"
    result = []
    for suffix in ("/", "/_cluster/health?timeout=2s"):
        out, err, status = run_command(
            client,
            shlex.join(
                [
                    "curl",
                    "--silent",
                    "--show-error",
                    "--fail",
                    "--noproxy",
                    "*",
                    "--max-time",
                    "5",
                    base + suffix,
                ]
            ),
        )
        if status:
            raise RuntimeError(err or out or "HTTP 请求失败")
        result.append(json.loads(out))
    node, health = result
    actual = node.get("version", {}).get("number", "")
    if node.get("tagline") != "You Know, for Search" or not actual.startswith("7."):
        raise ValueError("HTTP 响应不是预期的 Elasticsearch 7")
    if expected and actual != expected:
        raise ValueError(f"版本不匹配：期望 {expected}，实际 {actual}")
    if node.get("cluster_name") != values["cluster"] or node.get("name") != values["node"]:
        raise ValueError("集群名或节点名与配置不匹配")
    if health.get("cluster_name") != values["cluster"] or health.get("number_of_nodes") != 1:
        raise ValueError("集群名称或单节点数量不匹配")
    if health.get("timed_out") or health.get("status") not in ("green", "yellow"):
        raise ValueError("集群未达到可用状态：" + json.dumps(health, ensure_ascii=False))
    print_success(f"Elasticsearch {actual}，节点 {node['name']}，集群健康 {health['status']}")
    if health["status"] == "yellow":
        print_warning(
            "单节点可能因副本无法分配呈 yellow；请检查未分配分片，本功能不会自动修改索引副本数。"
        )


def _wait_ready(client, version, values):
    deadline = time.monotonic() + 60
    last_error = "服务尚未就绪"
    while time.monotonic() < deadline:
        _, _, status = run_command(client, "systemctl is-active elasticsearch.service")
        if status == 0:
            try:
                _health(client, values, version)
                return
            except (ValueError, RuntimeError) as exc:
                last_error = str(exc)
        time.sleep(2)
    print_error("启动验证超时：" + last_error)
    _logs(client)
    raise RuntimeError("启动后未通过健康验证，请根据日志处理，未自动停止或重启")


def _managed_config(client):
    unit, _ = _read(client, "cat " + SERVICE)
    if unit.splitlines()[0] != MARKER:
        raise ValueError("此服务不是本功能创建的实例；仅支持查看日志，不自动修改或启动")
    match = re.search(r"(?m)^WorkingDirectory=(.+)$", unit)
    if not match:
        raise ValueError("服务缺少安装目录")
    install = _path(match[1])
    config, _ = _read(client, "cat " + shlex.quote(install + "/config/elasticsearch.yml"))
    if not config.startswith(MARKER + "\n"):
        raise ValueError("配置不是本功能生成的格式")
    items = {}
    for line in config.splitlines()[1:]:
        if line.strip() and not line.lstrip().startswith("#"):
            key, value = line.split(":", 1)
            if key in items:
                raise ValueError("配置出现重复项")
            items[key] = json.loads(value)
    host = str(ipaddress.IPv4Address(items["http.host"]))
    return {
        "host": host,
        "port": _port(str(items["http.port"])),
        "cluster": _name(items["cluster.name"]),
        "node": _name(items["node.name"]),
        "logs": _path(items["path.logs"]),
    }


def _logs(client):
    out, _ = _read(client, "journalctl -u elasticsearch.service -n 80 --no-pager")
    print_info(out)
    try:
        values = _managed_config(client)
        path = values["logs"] + "/" + values["cluster"] + ".log"
        if _exists(client, path):
            out, _ = _read(client, "tail -n 80 -- " + shlex.quote(path))
            print_info(out)
    except (ValueError, RuntimeError, KeyError, IndexError) as exc:
        print_warning("应用日志未读取：" + str(exc))


def manage_elasticsearch(client):
    while True:
        print_info(
            "=== Elasticsearch 7 单节点管理 ===\n1. 安装指定版本\n2. 安装 ES 7 最新稳定版\n3. 检查安装环境\n4. 查看服务状态与集群健康\n5. 启动 Elasticsearch\n6. 查看最近日志\n0. 返回"
        )
        choice = menu_choice("请选择：", ["0", "1", "2", "3", "4", "5", "6"], default="0")
        if choice == "0":
            return
        try:
            if choice in ("1", "2"):
                if install_elasticsearch(client, latest=choice == "2") is False:
                    return False
            elif choice == "3":
                _environment(client)
            elif choice == "4":
                out, _ = _read(
                    client,
                    "systemctl show elasticsearch.service --property=ActiveState,SubState,FragmentPath,LimitNOFILE,LimitNPROC",
                )
                print_info(out)
                _health(client, _managed_config(client))
            elif choice == "5":
                values = _managed_config(client)
                if confirm_yes_no(
                    "确认执行 systemctl start elasticsearch.service？", default=False
                ):
                    _change(client, "systemctl start elasticsearch.service")
                    _wait_ready(client, None, values)
            else:
                _logs(client)
        except (ValueError, RuntimeError, OSError, KeyError, IndexError, TimeoutError) as exc:
            print_error(str(exc))
            return False

import os
import re
import shlex
from urllib.parse import urlencode

import requests
from colorama import Fore

from utils.choice import confirm_yes_no, menu_choice
from utils.file_utils import download_and_upload
from utils.output import print_error, print_info, print_success, print_warning
from utils.ssh_utils import run_command, run_command_live, check_result


def get_current_jdk_version(client, binary=None):
    candidates = [binary] if binary else ['java', '/usr/bin/java', '/usr/local/bin/java']
    if not binary:
        paths, _, _ = check_result(run_command(client, 'ls -d -- /usr/local/jdk*/bin/java'), (0, 2))
        candidates.extend(p for p in paths.splitlines() if re.fullmatch('/usr/local/jdk[0-9._-]+/bin/java', p))
    for path in candidates:
        out, err, code = check_result(run_command(client, shlex.quote(path) + ' -version'), (0, 127))
        if code == 0:
            match = re.search(r'version "([^"\n]+)"', out + err)
            if not match:
                raise RuntimeError('无法解析 Java 版本')
            return match[1]
    return ''


def get_foojay_jdk_package(major_version, distribution="temurin"):
    params = {
        "version": major_version,
        "package_type": "jdk",
        "operating_system": "linux",
        "architecture": "x64",
        "archive_type": "tar.gz",
        "latest": "available",
        "directly_downloadable": "true",
        "release_status": "ga",
        "libc_type": "glibc",
    }
    if distribution:
        params["distribution"] = distribution
    url = "https://api.foojay.io/disco/v3.0/packages?" + urlencode(params)
    headers = {"User-Agent": "AutoDeployKit/jdk-manager"}

    try:
        response = requests.get(url, headers=headers, timeout=(5, 20))
        response.raise_for_status()
        data = response.json()
    except Exception as e:
        print_error(f"获取 Foojay JDK{major_version} 版本信息失败: {e}")
        return None

    packages = data.get("result") if isinstance(data, dict) else None
    if not isinstance(packages, list):
        print_error("Foojay API 返回格式异常")
        return None

    for item in packages:
        if not isinstance(item, dict):
            continue
        download_url = item.get("links", {}).get("pkg_download_redirect") or item.get("direct_download_uri")
        if not download_url:
            continue
        filename = item.get("filename") or os.path.basename(download_url.split("?", 1)[0])
        if not re.fullmatch(r'[A-Za-z0-9_+.-]+[.]tar[.]gz', filename) or not download_url.startswith('https://'):
            continue
        version = item.get("java_version") or item.get("jdk_version") or str(major_version)
        distribution = item.get("distribution") or "OpenJDK"
        return {
            "version": str(version),
            "url": download_url,
            "filename": filename,
            "info_url": item.get("links", {}).get("pkg_info_uri"),
            "distribution": distribution,
        }

    if distribution:
        return get_foojay_jdk_package(major_version, distribution=None)

    print_error(f"未找到可直接下载的 Linux x64 JDK{major_version} tar.gz 包")
    return None


def _jdk_digest(package):
    info_url = package.get('info_url')
    if not info_url:
        return None
    if not re.fullmatch(r'https://api[.]foojay[.]io/disco/v3[.]0/ids/[a-zA-Z0-9-]+', info_url):
        raise RuntimeError('Foojay 包详情地址异常')
    try:
        with requests.get(info_url, timeout=(5, 20)) as response:
            response.raise_for_status()
            info, = response.json()['result']
    except (requests.RequestException, KeyError, TypeError, ValueError) as exc:
        raise RuntimeError('无法核对 Foojay 包详情') from exc
    if not isinstance(info, dict) or info.get('filename') != package['filename']:
        raise RuntimeError('Foojay 包详情与选定文件不一致')
    if str(info.get('checksum_type')).lower() != 'sha256':
        return None
    digest = str(info.get('checksum')).lower()
    if not re.fullmatch('[a-f0-9]{64}', digest):
        raise RuntimeError('Foojay SHA256 无效')
    return digest


def install_jdk(client, major_version):
    if not re.fullmatch('[1-9][0-9]*', str(major_version)):
        raise ValueError('JDK 主版本号必须为正整数')
    package = get_foojay_jdk_package(major_version)
    if not package:
        print_error(f"未找到JDK{major_version}的稳定版本信息")
        return False
    stable_version = package["version"]
    print_info(f"JDK{major_version}最新稳定版为：{stable_version} ({package['distribution']})")
    if not confirm_yes_no(f"是否安装JDK{major_version}？", default=False):
        print_warning("返回上一级")
        return None

    default_install_path = f"/usr/local/jdk{major_version}"
    install_path = input(Fore.MAGENTA + f"请输入JDK{major_version}安装目录 (默认: {default_install_path}): ").strip()
    if not install_path:
        install_path = default_install_path
    install_path = install_path.strip().replace("\\", "/")
    if not install_path.startswith("/"):
        print_error("安装目录必须是绝对路径")
        return False

    print_info(f"开始安装JDK{major_version} " + stable_version + "......\n")
    print_success(f"JDK{major_version}将安装到: " + install_path + "\n")

    if check_result(run_command(client, f"test -e {shlex.quote(install_path)}"), (0, 1))[2] == 0:
        print_error("安装目录已存在，请更换目录或手动处理后重试：" + install_path)
        return False

    print_info("开始下载二进制包")
    url = package["url"]
    filename = package["filename"]
    local_path = os.path.join("packages", filename)
    remote_path = "/usr/local/src/" + filename
    quoted_remote_path = shlex.quote(remote_path)
    quoted_install_path = shlex.quote(install_path)

    try:
        download_and_upload(client, url, local_path, remote_path, expected_sha256=_jdk_digest(package))
    except RuntimeError as e:
        print_error(f"本地下载或上传失败，中止安装: {e}")
        print_warning("返回上一级菜单\n")
        return False
    

    cmds = [
        f"mkdir -- {quoted_install_path}",
        f"tar zxf {quoted_remote_path} -C {quoted_install_path} --strip-components=1",
    ]

    for cmd in cmds:
        _, cmd_status = run_command_live(client, cmd)
        if cmd_status != 0:
            print_error(f"\n命令执行失败: {cmd}")
            print_warning("中止当前操作，返回上一级菜单\n")
            return False

    current_version = get_current_jdk_version(client, install_path.rstrip('/') + '/bin/java')
    actual = current_version.removeprefix('1.').replace('_', '.')
    expected = stable_version.removeprefix('1.').split('+')[0].replace('_', '.')
    if actual.split('.')[0] != str(major_version) or ('.' in expected and actual.split('+')[0] != expected):
        print_error(f'Java 版本验证失败，预期 {stable_version}，实际 {current_version or "未知"}')
        return False
    if confirm_yes_no("是否配置JAVA_HOME环境变量？", default=False):
        profile = f'\nexport JAVA_HOME={quoted_install_path}\nexport PATH="$PATH:$JAVA_HOME/bin"\n'
        check_result(run_command(client, 'tee -a /etc/profile', stdin_text=profile))
        print_success("JAVA_HOME 已写入，重新登录后生效")
    print_info("安装完成！当前Java版本：" + current_version)
    return None


def manage_jdk(client):
    while True:
        current_version = get_current_jdk_version(client)
        print("========== JDK软件管理 ==========")
        if current_version:
            print_info("当前Java版本：" + current_version)
        else:
            print_warning("当前未检测到Java")
        print("1. 安装JDK")
        print("0. 返回/跳过")
        choice = menu_choice("请选择操作编号: ", valid_choices=["1", "0"], default="0")
        if choice == "1":
            major_version = input(Fore.MAGENTA + "请输入要安装的JDK主版本号 (例如 8, 11, 17, 21): ").strip()
            if not major_version:
                print_error("主版本号不能为空")
                continue
            if install_jdk(client, major_version) is False:
                return False
        elif choice == "0":
            break
        else:
            print_warning("无效选项，请重新输入", log_output=False)

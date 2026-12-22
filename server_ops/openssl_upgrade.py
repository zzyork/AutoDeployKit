import re

from server_ops.pkg_ops import confirmed_transaction
from utils.choice import menu_choice
from utils.output import print_error, print_info, print_success
from utils.ssh_utils import check_result, run_command


def _series(version):
    if re.fullmatch(r'1[.]1[.]1[a-z]*', version):
        return '1.1.1'
    if re.fullmatch(r'3[.][0-9]+[.][0-9]+', version):
        return '3.'
    return None


def _library_version(client):
    # 多架构安装时 RPM 会逐包输出，只有所有架构版本一致才继续。
    command = r"rpm -q --qf '%{VERSION}\n' openssl-libs"
    output, _, code = check_result(run_command(client, command), (0, 1))
    versions = set(output.splitlines())
    if code or len(versions) != 1:
        raise RuntimeError('无法确定唯一的 openssl-libs 版本')
    return versions.pop()


def _openssl_version(client):
    out, _, _ = check_result(run_command(client, '/usr/bin/openssl version'))
    match = re.match(r'OpenSSL ([0-9]+[.][0-9]+[.][0-9]+[a-z]*)(?= |$)', out)
    if not match:
        raise RuntimeError('无法解析 OpenSSL 版本')
    return match[1]


def _package_change(client, operation, packages):
    result = confirmed_transaction(client, operation, packages)
    if not result:
        return result
    versions = check_result(run_command(client, f'rpm -q {packages}'))[0]
    print_success(f'已验证安装的软件包：{versions}')
    return True


def _upgrade(client, series):
    owner = check_result(run_command(client, 'rpm -qf --qf %{NAME} /usr/bin/openssl'))[0]
    if owner != 'openssl':
        raise RuntimeError('系统 OpenSSL 不属于发行版 openssl 软件包')
    before = _openssl_version(client)
    if _series(before) != series or _series(_library_version(client)) != series:
        print_error('当前 OpenSSL 版本与选择的系列不符')
        return False
    result = _package_change(client, 'upgrade', 'openssl openssl-libs')
    if not result:
        return result
    after = _openssl_version(client)
    if _series(after) != series or _series(_library_version(client)) != series:
        print_error('升级后版本系列发生变化，请核查发行版软件包')
        return False
    print_info('当前 OpenSSL 版本：' + after)
    return True


def upgrade_openssl_1_1_1(client):
    return _upgrade(client, '1.1.1')


def upgrade_openssl_v3(client):
    return _upgrade(client, '3.')


def fix_libssl_so3(client):
    package = _library_version(client)
    if _series(package) != '3.':
        print_error('仅支持发行版 OpenSSL 3 运行库')
        return False
    result = _package_change(client, 'reinstall', 'openssl-libs')
    if result:
        check_result(run_command(client, 'rpm -V openssl-libs'))
        version = _openssl_version(client)
        if _series(version) != '3.' or _series(_library_version(client)) != '3.':
            raise RuntimeError('运行库修复后 OpenSSL 版本系列异常')
        print_success('运行库校验通过，当前 OpenSSL ' + version)
    return result


def install_perl_cpan(client):
    return _package_change(client, 'install', 'perl-CPAN perl-IPC-Cmd')


def manage_ssl(client):
    while True:
        output = _library_version(client)
        if not _series(output):
            print_error('需要由 RPM 管理的 OpenSSL 1.1.1 或 3.x')
            return False
        print_info(f'发行版 OpenSSL 运行库：{output}')
        print('1. 按发行版仓库升级 OpenSSL')
        actions = {'1': upgrade_openssl_1_1_1}
        if _series(output) == '3.':
            print('2. 通过发行版软件包修复运行库\n3. 安装 Perl CPAN 和 IPC::Cmd')
            actions = {'1': upgrade_openssl_v3, '2': fix_libssl_so3, '3': install_perl_cpan}
        choice = menu_choice('请选择操作编号（0 返回）: ', valid_choices=[*actions, '0'], default='0')
        if choice == '0':
            return
        if actions[choice](client) is False:
            return False

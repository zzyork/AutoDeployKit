from server_check.common import FAILED, valid_service_state
from utils.output import print_error
from utils.ssh_utils import run_command


def security_info(client, filename, config=None, alerts=None):
    alerts = alerts if alerts is not None else []
    errors = []
    permit_root_login, err, status = run_command(client, "grep -iE '^[[:space:]]*PermitRootLogin' /etc/ssh/sshd_config")
    if status == 1 and not err:
        permit_root_login = '未配置'
    elif status or err or not permit_root_login:
        errors.append('Root 远程登录检查：' + err)

    password_expired_policy, err, status = run_command(client, 'chage -l root')
    if status or err or not password_expired_policy:
        errors.append('密码策略：' + err)

    last_login, err, status = run_command(client, 'last -n 5')
    if status or err:
        errors.append('最近登录记录：' + err)

    failed_login, err, status = run_command(client, 'lastb -n 5')
    if status or err:
        errors.append('失败登录记录：' + err)

    firewalld_status, err, status = run_command(client, 'systemctl is-active firewalld')
    if not valid_service_state(firewalld_status, status):
        errors.append('防火墙状态：' + err)
    elif firewalld_status != 'active':
        alerts.append(f"⚠️ **防火墙状态：** {firewalld_status}")

    selinux_status, err, status = run_command(client, 'getenforce')
    if status or err or not selinux_status:
        errors.append('SELinux 状态：' + err)

    if errors:
        print_error("获取安全配置出错：" + "; ".join(errors))
        if alerts is not None:
            alerts.append(FAILED + "安全配置：" + "、".join(e.split('：')[0] for e in errors))

    if 'permitrootlogin yes' in ' '.join(permit_root_login.lower().split()):
        alerts.append(f"⚠️ **Root 远程登录：** {permit_root_login.strip()}")

    with open(filename, "a", encoding="utf-8") as f:
        f.write("## 三、安全配置\n\n")
        f.write(f"- **Root 远程登录检查：** `{permit_root_login.strip()}`\n")
        f.write(f"- **防火墙状态：** {firewalld_status.strip()}\n")
        f.write(f"- **SeLinux 状态：** `{selinux_status.strip()}`\n\n")
        f.write("### 密码策略\n\n```text\n")
        f.write(f"{password_expired_policy.strip()}\n" if password_expired_policy.strip() else "无\n")
        f.write("```\n\n")
        f.write("### 最近登录记录\n\n```text\n")
        f.write(f"{last_login.strip()}\n" if last_login.strip() else "无\n")
        f.write("```\n\n")

        if failed_login.strip():
            f.write("### 失败登录记录\n\n```text\n")
            f.write(f"{failed_login.strip()}\n")
            f.write("```\n\n")

        f.write("---\n\n")
    return None

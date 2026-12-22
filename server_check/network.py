from server_check.common import FAILED
from utils.output import print_error
from utils.ssh_utils import run_command


def network_info(client, filename, config=None, alerts=None):
    errors = []
    ports, err, status = run_command(client, 'ss -lntH')
    if status == 127:
        ports, err, status = run_command(client, 'netstat -lnt')
    if status or err:
        errors.append('开放端口列表：' + (err or f'退出码 {status}'))
    else:
        ports = '\n'.join(row.split()[3] for row in ports.splitlines() if 'LISTEN' in row)

    network, err, status = run_command(
        client,
        "ip -o -4 addr | awk '!/docker|veth|br-|cni|flannel|tun|kube/ && $2!=\"lo\" {print $2, $4}' | uniq",
    )
    if status != 0 or err or not network.strip():
        errors.append("网卡地址信息：" + (err.strip() or network.strip() or f"退出码 {status}"))

    if errors:
        print_error("获取网络信息出错：" + "; ".join(errors))
        if alerts is not None:
            alerts.append(FAILED + "网络信息：" + "、".join(e.split('：')[0] for e in errors))
        return None

    rows = [line.split() for line in network.strip().splitlines() if line.strip()]

    with open(filename, "a", encoding="utf-8") as f:
        f.write("## 五、网络与端口\n\n")
        f.write("### 开放端口列表\n\n```text\n")
        f.write(f"{ports.strip()}\n" if ports.strip() else "无\n")
        f.write("```\n\n")

        if rows:
            f.write("### 网卡地址信息\n\n")
            f.write("| 接口 | 地址 |\n")
            f.write("| --- | --- |\n")
            for row in rows:
                if len(row) >= 2:
                    f.write(f"| {row[0]} | {row[1]} |\n")
            f.write("\n")

        f.write("---\n\n")
    return None

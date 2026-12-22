import re
import shlex
from pathlib import Path

from utils.ssh_utils import run_command, run_command_live
from utils.output import print_info, print_success, print_warning, print_error
from utils.choice import confirm_yes_no
from utils.menu_runner import run_menu


SERVICE_RE = re.compile(r"^[A-Za-z0-9_.+-]+$")


def is_valid_service_name(service):
    return bool(SERVICE_RE.fullmatch(service))


def is_valid_port_rule(rule):
    if "/" not in rule:
        return False
    port_part, proto = rule.split("/", 1)
    if proto not in {"tcp", "udp"}:
        return False
    bounds = port_part.split("-", 1)
    if not all(part.isascii() and part.isdigit() and len(part) <= 5 for part in bounds):
        return False
    nums = [int(part) for part in bounds]
    return all(1 <= num <= 65535 for num in nums) and (len(nums) == 1 or nums[0] <= nums[1])


def manage_firewalld(client):
    print_info("检查 firewalld 状态 ...")
    output, err, _ = run_command(client, "systemctl is-active firewalld")
    status = output.strip()

    if err or status not in ["active", "inactive"]:
        print_warning("无法确定 firewalld 状态，跳过处理")
        return

    print_info(f"当前 firewalld 状态：{status}")
    if status == "inactive":
        if confirm_yes_no("\nfirewalld 处于关闭状态，是否开启？", default=False):
            print_info("正在开启 firewalld ...")
            _, status = run_command_live(client, "systemctl start firewalld")
            if status == 0:
                print_success("firewalld 已开启")
            else:
                print_error("开启 firewalld 失败")
            if confirm_yes_no("\n是否配置 firewalld 开机自启？", default=False):
                _, status = run_command_live(client, "systemctl enable firewalld")
                if status == 0:
                    print_success("firewalld 已配置开机自启")
                else:
                    print_error("配置 firewalld 开机自启失败")
        else:
            print_warning("保留 firewalld 当前状态")
    elif status == "active":
        if confirm_yes_no("\nfirewalld 处于开启状态，是否关闭？", default=False):
            print_info("正在关闭 firewalld ...")
            _, status = run_command_live(client, "systemctl stop firewalld")
            if status == 0:
                print_success("firewalld 已关闭")
            else:
                print_error("关闭 firewalld 失败")
            if confirm_yes_no("\n是否关闭firewalld 开机自启？", default=False):
                _, status = run_command_live(client, "systemctl disable firewalld")
                if status == 0:
                    print_success("firewalld 已配置关闭开机自启")
                else:
                    print_error("配置 firewalld 关闭开机自启失败")
        else:
            print_warning("保留 firewalld 当前状态")

def list_rules(client):
    services, _, status = run_command(client, "firewall-cmd --list-services")
    if status != 0:
        print_error("获取防火墙服务列表失败")
        return None
    ports, _, status = run_command(client, "firewall-cmd --list-ports")
    if status != 0:
        print_error("获取防火墙端口列表失败")
        return None
    print_info("当前防火墙已开放的服务：")
    print(services.strip() + "\n" if services.strip() else "无")
    print_info("当前防火墙已开放的端口：")
    print(ports.strip() if ports.strip() else "无")

def resolve_services_for_port(client, port):
    # Query remote firewalld service definitions to map port -> service names.
    cmd = (
        f"grep -R --include='*.xml' -n 'port=\"{port}\"' "
        "/etc/firewalld/services /usr/lib/firewalld/services 2>/dev/null"
    )
    output, err, status = run_command(client, cmd)
    if status != 0 or not output.strip():
        return []
    services = []
    for line in output.splitlines():
        path = line.split(":", 1)[0]
        name = Path(path).stem
        if name:
            services.append(name)
    # de-dup preserve order
    seen = set()
    dedup = []
    for s in services:
        if s not in seen:
            dedup.append(s)
            seen.add(s)
    return dedup

def add_rules(client):
    services, _, status = run_command(client, "firewall-cmd --get-services")
    if status != 0:
        print_error("获取防火墙服务列表失败")
        return
    services_list = services.split()
    while True:
        rules = re.findall(
            r"[^\s,，]+",
            input("请输入需要开放的端口或服务（逗号或空格分隔，如 80/tcp,443/tcp,http）： "),
        )
        if any(rules):
            break
        print_error("输入不能为空，请重新输入")

    # 整批校验后再解析服务映射，任何非法项都不得产生远程写入。
    for rule in rules:
        if rule in services_list and is_valid_service_name(rule):
            continue
        if not is_valid_port_rule(rule if "/" in rule else f"{rule}/tcp"):
            print_error(f"端口或服务 {rule} 非法：服务必须已定义，端口范围为 1-65535，协议为 tcp/udp")
            return

    zone, _, status = run_command(client, "firewall-cmd --get-default-zone")
    zone = zone.strip()
    if status != 0 or not is_valid_service_name(zone):
        print_error("获取默认防火墙 zone 失败，取消添加")
        return
    commands = []
    protocol = None
    for rule in dict.fromkeys(rules):
        if rule not in services_list and rule.isdigit():
            candidates = [s for s in resolve_services_for_port(client, rule) if s in services_list]
            if len(candidates) == 1:
                rule = candidates[0]
            elif len(candidates) > 1:
                print_info(f"端口 {rule} 对应多个服务：")
                for idx, svc in enumerate(candidates, 1):
                    print(f"{idx}) {svc}")
                choice = input("请输入序号选择服务（直接回车跳过映射）： ").strip()
                if choice in {str(i) for i in range(1, len(candidates) + 1)}:
                    rule = candidates[int(choice) - 1]

        if rule in services_list:
            if not is_valid_service_name(rule):
                print_error("服务名格式非法，取消整批操作")
                return
            option = "service"
        else:
            if "/" not in rule:
                if protocol is None:
                    while True:
                        protocol = input("请输入未指定协议的端口所用协议（tcp/udp），默认tcp： ").strip().lower()
                        if protocol in {"tcp", "udp", ""}:
                            protocol = protocol or "tcp"
                            break
                        print_error("协议类型输入错误，请重新输入")
                rule = f"{rule}/{protocol}"
            option = "port"
        command = f"firewall-cmd --permanent --zone={shlex.quote(zone)} --add-{option}={shlex.quote(rule)}"
        if command not in commands:
            commands.append(command)

    print_info(f"目标服务器：{client.get_transport().getpeername()[0]}")
    print_info(f"将在默认 zone（{zone}）的永久配置中放行以下端口/范围或服务，暂不改变运行时规则：")
    for command in commands:
        print_info(command)
    if not confirm_yes_no("是否执行以上整批添加命令？", default=False):
        print_info("已取消添加")
        return
    for index, command in enumerate(commands, 1):
        _, status = run_command_live(client, command)
        if status != 0:
            print_error(f"添加失败：{command}；此前成功 {index - 1} 项，已保留永久配置，未自动重载")
            return
        print_success(f"已添加永久规则：{command}")

    print_info("拟执行：firewall-cmd --reload；将所有永久配置应用到运行时，包括已有未应用的更改")
    if confirm_yes_no("是否重新加载防火墙以应用更改？", default=False):
        _, status = run_command_live(client, "firewall-cmd --reload")
        if status != 0:
            print_error("防火墙重载失败；永久规则已添加，请检查运行时状态")
            return
        print_success("防火墙重载完成\n")
        list_rules(client)
    else:
        print_info("永久规则已添加，尚未重载应用到运行时")

def delete_rules(client):
    services, _, status = run_command(client, "firewall-cmd --list-services")
    if status != 0:
        print_error("获取防火墙服务列表失败")
        return None
    ports, _, status = run_command(client, "firewall-cmd --list-ports")
    if status != 0:
        print_error("获取防火墙端口列表失败")
        return None
    while True:
        rule = input("请输入需要删除的端口或服务： ").strip()
        if rule != "":
            break
        print_error("输入不能为空，请重新输入")

    services_list = services.split()
    if "/" not in rule and rule.isdigit():
        candidates = [s for s in resolve_services_for_port(client, rule) if s in services_list]
        if len(candidates) == 1:
            rule = candidates[0]
        elif len(candidates) > 1:
            print_info(f"端口 {rule} 对应多个服务：")
            for idx, svc in enumerate(candidates, 1):
                print(f"{idx}) {svc}")
            choice = input("请输入序号选择服务（直接回车跳过映射）： ").strip()
            if choice.isdigit():
                choice_idx = int(choice)
                if 1 <= choice_idx <= len(candidates):
                    rule = candidates[choice_idx - 1]

    if rule in services_list:
        if not is_valid_service_name(rule):
            print_error("服务名格式非法，取消操作")
            return None
        _ , status = run_command_live(client, f"firewall-cmd --permanent --remove-service={shlex.quote(rule)}")
        if status == 0:
            print_success(f"服务 {rule} 已成功从防火墙删除")
        else:
            print_error(f"从防火墙删除服务 {rule} 失败")
            return None
    else:
        ports_list = ports.split()
        port_matches = []
        if "/" in rule:
            if rule in ports_list:
                port_matches = [rule]
        else:
            for p in ports_list:
                port_part = p.split("/")[0]
                if port_part == rule:
                    port_matches.append(p)

        if port_matches:
            for p in port_matches:
                if not is_valid_port_rule(p):
                    print_error(f"端口规则 {p} 非法，取消操作")
                    return None
                _ , status = run_command_live(client, f"firewall-cmd --permanent --remove-port={shlex.quote(p)}")
                if status == 0:
                    print_success(f"端口 {rule} 已成功从防火墙删除")
                else:
                    print_error(f"从防火墙删除端口 {rule} 失败")
                    return None
        else:
            print_error(f"防火墙中不存在端口或服务 {rule}，请确认后重试")
            return None
    
    if confirm_yes_no("是否重新加载防火墙以应用更改？", default=True):
        run_command_live(client, "firewall-cmd --reload")
        print_success("防火墙重载完成\n")
        list_rules(client)

operations = {
    "1": ("防火墙 (firewalld) 开关", manage_firewalld),
    "2": ("添加防火墙开放端口或服务", add_rules),
    "3": ("删除防火墙开放端口或服务", delete_rules),
    "4": ("查看防火墙开放端口或服务", list_rules),
}

def manage_firewall_selinux(clients):
    return run_menu("防火墙管理", operations, clients)

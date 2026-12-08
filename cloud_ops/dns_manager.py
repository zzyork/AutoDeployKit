"""公网 DNS 交互流程；所有变更先预览、确认，再调用单次写接口。"""

import ipaddress
import json
import re
from dataclasses import replace
from typing import Callable, Optional

from rich.console import Console
from rich.table import Table

from utils.choice import confirm_yes_no, menu_choice
from utils.output import print_info, print_success, print_warning

from .dns_providers import AlibabaDNS, CloudError, DNSProvider, HuaweiDNS, Record, TencentDNS, Zone

# 表格和菜单使用 Rich；状态提示复用共享函数并关闭日志，避免持久化真实解析数据。
console = Console(markup=False, highlight=False)
RECORD_TYPES = {"A", "AAAA", "CNAME", "MX", "TXT", "CAA", "SRV", "NS"}


def _ask(prompt: str, default: Optional[str] = None) -> str:
    suffix = f" [{default}]" if default is not None else ""
    value = input(prompt + suffix + ": ").strip()
    if not value and default is not None:
        return default
    if not value:
        raise ValueError("输入不能为空，已取消本次操作。")
    return value


def _dns_name(value: str, *, record: bool = False) -> str:
    name = value.removesuffix(".").encode("idna").decode("ascii").lower()
    if not name or len(name) > 253:
        raise ValueError("域名长度无效。")
    for index, label in enumerate(name.split(".")):
        if record and index == 0 and label == "*":
            continue
        pattern = (
            r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?"
            if record
            else r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
        )
        if not re.fullmatch(pattern, label):
            raise ValueError("域名标签无效；通配符只能出现在主机记录的最左侧。")
    return name


def full_name(zone: Zone, name: str) -> str:
    domain = _dns_name(zone.name)
    if name == "@":
        return domain
    normalized = _dns_name(name, record=True)
    if normalized == domain or normalized.endswith("." + domain):
        return normalized
    if name.endswith("."):
        raise ValueError("完整主机记录必须属于当前域名。")
    return _dns_name(normalized + "." + domain, record=True)


def _integer(value: str, maximum: int, minimum: int = 0) -> int:
    try:
        number = int(value)
    except ValueError:
        raise ValueError("请输入有效整数。") from None
    if not minimum <= number <= maximum:
        raise ValueError(f"整数必须在 {minimum}–{maximum} 之间。")
    return number


def validate_record(provider: DNSProvider, zone: Zone, record: Record) -> None:
    if record.type not in RECORD_TYPES:
        raise ValueError("当前仅支持编辑 A、AAAA、CNAME、MX、TXT、CAA、SRV、NS 记录。")
    full_name(zone, record.name)
    maximum = 604800 if isinstance(provider, TencentDNS) else 2147483647
    _integer(str(record.ttl), maximum, 1)
    if record.type == "MX" and isinstance(provider, AlibabaDNS):
        _integer(str(record.priority), 50, 1)
    else:
        _integer(str(record.priority), 65535)
    if not record.values or (not provider.multiple_values and len(record.values) != 1):
        raise ValueError("该厂商的单条记录只能填写一个值；华为云记录集支持多值。")
    for value in record.values:
        if not value or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("记录值不能为空或包含控制字符。")
        if record.type in {"A", "AAAA"}:
            try:
                address = ipaddress.ip_address(value)
            except ValueError:
                raise ValueError("IP 地址格式无效。") from None
            if address.version != (4 if record.type == "A" else 6) or "%" in value:
                raise ValueError("IP 地址与记录类型不匹配，或包含 IPv6 区域标识。")
        elif record.type in {"CNAME", "NS"}:
            _dns_name(value)
        elif record.type == "MX":
            if provider.multiple_values:
                parts = value.split()
                if len(parts) != 2:
                    raise ValueError("华为云 MX 值格式为：优先级 邮件服务器域名。")
                _integer(parts[0], 65535)
                _dns_name(parts[1])
            else:
                _dns_name(value)
        elif record.type == "SRV":
            parts = value.split()
            if len(parts) != 4:
                raise ValueError("SRV 值格式为：优先级 权重 端口 目标域名。")
            for number in parts[:3]:
                _integer(number, 65535)
            if parts[3] != ".":
                _dns_name(parts[3])
        elif record.type == "CAA":
            match = re.fullmatch(r'(\d+)\s+(issue|issuewild|iodef)\s+"[^"\r\n]*"', value)
            if not match:
                raise ValueError(
                    'CAA 值格式为：0 issue "ca.example"（支持 issue、issuewild、iodef）。'
                )
            _integer(match[1], 255)


def _guard(zone: Zone, record: Record) -> None:
    if (
        record.protected
        or record.type == "SOA"
        or (record.type == "NS" and full_name(zone, record.name) == _dns_name(zone.name))
    ):
        raise ValueError("系统、锁定、SOA 和根域 NS 记录受到保护，已取消。")
    if any(record.extra.get(key) for key in ("alias_target", "health_check_id", "monitor_status")):
        raise ValueError("该记录关联别名、健康检查或 D 监控，请在厂商控制台管理。")


def _show_records(records: list[Record], title: str, *, multiple_values: bool = False) -> None:
    table = Table(title=title)
    for column in ("序号", "记录 ID", "主机记录", "类型", "值", "TTL", "线路", "MX 优先级", "状态"):
        table.add_column(column, overflow="fold")
    for index, record in enumerate(records, 1):
        table.add_row(
            str(index),
            record.id or "待创建",
            record.name,
            record.type,
            "\n".join(record.values),
            str(record.ttl),
            record.line,
            ("见记录值" if multiple_values else str(record.priority))
            if record.type == "MX"
            else "—",
            record.status,
        )
    console.print(table)


def _read_record(provider: DNSProvider, zone: Zone, old: Optional[Record] = None) -> Record:
    if old is None:
        name = _ask("主机记录（@、www、*.test 或以点结尾的完整域名）")
        fqdn = full_name(zone, name)
        if provider.multiple_values:
            name = fqdn + "."
        else:
            domain = _dns_name(zone.name)
            name = "@" if fqdn == domain else fqdn[: -(len(domain) + 1)]
        record_type = _ask("记录类型（A/AAAA/CNAME/MX/TXT/CAA/SRV/NS）", "A").upper()
        line = _ask("解析线路（腾讯云填线路名称，其他厂商填线路 ID）", provider.default_line)
        record = Record("", name, record_type, (), 600, line, priority=10)
    else:
        record = old
        print_info("修改记录值和 TTL；主机记录、类型、线路及其他属性保持当前值。", log_output=False)

    if record.type not in RECORD_TYPES:
        raise ValueError("该类型目前只支持查看，请在厂商控制台编辑。")
    if provider.multiple_values:
        print_warning(
            "华为云按整个记录集修改：输入完整值列表，每行一个，空行结束；首行留空保留原值。",
            log_output=False,
        )
        if record.type == "MX":
            print_info("每行格式：10 mail.example.com.", log_output=False)
        values = []
        while True:
            value = input("记录值: ").strip()
            if not value:
                break
            if record.type == "TXT" and not value.startswith('"'):
                value = json.dumps(value, ensure_ascii=False)
            values.append(value)
        new_values = tuple(values) if values else record.values
    else:
        if record.type == "MX":
            print_info("记录值只填邮件服务器域名，优先级单独填写。", log_output=False)
        new_values = (_ask("记录值", record.values[0] if record.values else None),)

    ttl = _integer(_ask("TTL（秒）", str(record.ttl)), 2147483647, 1)
    priority = record.priority
    if record.type == "MX" and not provider.multiple_values:
        maximum, minimum = (50, 1) if isinstance(provider, AlibabaDNS) else (65535, 0)
        priority = _integer(_ask("MX 优先级", str(priority)), maximum, minimum)
    updated = replace(record, values=new_values, ttl=ttl, priority=priority)
    validate_record(provider, zone, updated)
    return updated


def change_record(
    provider: DNSProvider, zone: Zone, action: str, selected: Optional[Record] = None
) -> None:
    old = None
    if selected is not None:
        _guard(zone, selected)
        old = provider.get_record(zone, selected.id)
        _guard(zone, old)
        _show_records(
            [old], "当前记录（华为云为完整记录集）", multiple_values=provider.multiple_values
        )
    updated = None if action == "delete" else _read_record(provider, zone, old)
    if updated is not None:
        _guard(zone, updated)
        _show_records([updated], "拟写入记录", multiple_values=provider.multiple_values)
    operation = {"create": "新增", "update": "修改", "delete": "删除"}[action]
    print_info(f"厂商：{provider.name}；域名：{zone.name}；操作：{operation}", log_output=False)
    if action == "delete" and provider.multiple_values:
        print_warning("删除将移除整个记录集及其全部值。", log_output=False)
    if not confirm_yes_no("确认执行以上变更？", default=False):
        print_info("已取消。", log_output=False)
        return
    if old is not None and provider.get_record(zone, old.id) != old:
        raise CloudError("确认期间记录已变化，已取消；请刷新后重新操作。")
    # ponytail: 写前复查降低并发覆盖风险；厂商接口无统一条件写入，仍存在复查后的竞态窗口。
    if action == "delete" and old is not None:
        provider.delete_record(zone, old)
    elif updated is not None:
        provider.save_record(zone, updated, create=action == "create")
    print_success(
        "云 API 已接受变更。请刷新记录核对；公网生效还受 DNS 缓存和 TTL 影响。",
        log_output=False,
    )


def _manage_zone(provider: DNSProvider, zone: Zone) -> None:
    while True:
        records = provider.list_records(zone)
        _show_records(
            records, f"{provider.name} / {zone.name}", multiple_values=provider.multiple_values
        )
        console.print("1. 刷新记录\n2. 新增记录\n3. 修改记录\n4. 删除记录\n0. 返回域名列表")
        choice = menu_choice(valid_choices=("0", "1", "2", "3", "4"), default="0")
        if choice == "0":
            return
        if choice == "1":
            continue
        if choice == "2":
            change_record(provider, zone, "create")
        elif records:
            index = _integer(_ask("要操作的记录序号（0 取消）"), len(records))
            if index:
                change_record(
                    provider, zone, "update" if choice == "3" else "delete", records[index - 1]
                )
        else:
            print_warning("当前域名没有可操作记录。", log_output=False)


def manage_dns() -> None:
    providers: dict[str, Callable[[], DNSProvider]] = {
        "1": TencentDNS,
        "2": HuaweiDNS,
        "3": AlibabaDNS,
    }
    while True:
        console.print("\n公网 DNS\n1. 腾讯云 DNSPod\n2. 华为云 DNS\n3. 阿里云 DNS\n0. 返回")
        choice = menu_choice(valid_choices=("0", *providers), default="0")
        if choice == "0":
            return
        provider = providers[choice]()
        if isinstance(provider, HuaweiDNS):
            print_info(
                f"当前华为云企业项目：{provider.enterprise_project_id}（0 为默认企业项目）；其他项目可设置 HUAWEICLOUD_SDK_ENTERPRISE_PROJECT_ID 后重新进入。",
                log_output=False,
            )
        while True:
            zones = provider.list_zones()
            table = Table(title=provider.name + " / 公网域名")
            for column in ("序号", "域名", "域名 ID"):
                table.add_column(column, overflow="fold")
            for index, zone in enumerate(zones, 1):
                table.add_row(str(index), zone.name, zone.id)
            console.print(table)
            if not zones:
                print_warning("当前查询范围内没有可见的公网域名。", log_output=False)
                break
            index = _integer(_ask("域名序号（0 返回厂商选择）"), len(zones))
            if not index:
                break
            _manage_zone(provider, zones[index - 1])

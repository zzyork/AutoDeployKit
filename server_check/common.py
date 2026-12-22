import json
import os
import re
from pathlib import Path

from utils.output import print_warning


FAILED = "❌ 采集失败："
SKIPPED = "⏭️ 跳过："


def valid_service_state(state, status):
    if state == 'active':
        return status == 0
    return status in (0, 3) and state in ('inactive', 'failed', 'activating', 'deactivating', 'reloading')


DEFAULT_CONFIG = {
    "checks": [
        "server_info",
        "system_resources",
        "security_info",
        "service_status",
        "network_info",
        "docker_status",
        "supervisor_status",
        "log_error",
        "monitors",
    ],
    "thresholds": {
        "cpu_warning": 80,
        "cpu_critical": 95,
        "mem_warning": 80,
        "mem_critical": 95,
        "disk_warning": 80,
        "disk_critical": 90,
        "swap_warning": 50,
        "swap_critical": 80,
    },
    "logs": {
        "days": 30,
        "lines": 200,
        "paths": [
            "/var/log/messages",
            "/var/log/secure",
            "/var/log/nginx/error.log",
            "/var/log/mysql/error.log",
            "/var/log/mysqld.log",
            "/var/log/rabbitmq/rabbitmqd-error.log",
        ],
    },
    "services": [
        {"name": "sshd", "candidates": ["sshd"]},
        {"name": "crond", "candidates": ["crond"]},
        {"name": "chronyd", "candidates": ["chronyd"]},
        {"name": "firewalld", "candidates": ["firewalld"]},
        {"name": "NetworkManager", "candidates": ["NetworkManager"]},
        {"name": "nginx", "candidates": ["nginx"]},
        {"name": "mysqld", "candidates": ["mysqld"]},
        {"name": "redis", "candidates": ["redis"]},
        {"name": "rabbitmq", "candidates": ["rabbitmq-server", "rabbitmqd", "rabbitmq"]},
        {"name": "docker", "candidates": ["docker", "dockerd"]},
        {"name": "minio", "candidates": ["minio"]},
        {"name": "supervisord", "candidates": ["supervisord"]},
        {"name": "prometheus", "candidates": ["prometheus"]},
        {"name": "node-exporter", "candidates": ["node-exporter"]},
        {"name": "mysqld-exporter", "candidates": ["mysqld-exporter"]},
        {"name": "keepalived", "candidates": ["keepalived"]},
        {"name": "DmServiceDMSERVER", "candidates": ["DmServiceDMSERVER"]},
    ],
}


def _merge_config(default, override):
    merged = default.copy()
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge_config(merged[key], value)
        else:
            merged[key] = value
    return merged


SERVICE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.@-]*")


def _validate_config(config):
    checks = config["checks"]
    if not isinstance(checks, list) or not checks or any(c not in DEFAULT_CONFIG["checks"] for c in checks):
        raise ValueError("checks 必须为非空的已知检查项列表")
    for key in ("thresholds", "logs"):
        if not isinstance(config[key], dict) or config[key].keys() != DEFAULT_CONFIG[key].keys():
            raise ValueError(f"{key} 必须是仅含支持字段的对象")
    thresholds = config["thresholds"]
    for resource in ("cpu", "mem", "disk", "swap"):
        warning = thresholds[resource + "_warning"]
        critical = thresholds[resource + "_critical"]
        if any(type(v) not in (int, float) for v in (warning, critical)) or not 0 <= warning <= critical <= 100:
            raise ValueError(f"thresholds.{resource} 需满足 0 ≤ warning ≤ critical ≤ 100")
    logs = config["logs"]
    for key in ("days", "lines"):
        if type(logs[key]) is not int or logs[key] <= 0:
            raise ValueError(f"logs.{key} 必须为正整数")
    if not isinstance(logs["paths"], list) or any(
        not isinstance(p, str) or not p.startswith('/') or re.search(r'[\x00-\x1f]', p)
        for p in logs["paths"]
    ):
        raise ValueError("logs.paths 必须为绝对路径列表")
    if not isinstance(config["services"], list):
        raise ValueError("services 必须为列表")
    for item in config["services"]:
        if isinstance(item, str):
            item = {"name": item}
        if not isinstance(item, dict) or item.keys() - {"name", "candidates"}:
            raise ValueError("services 条目格式非法")
        name = item.get("name")
        candidates = item.get("candidates", [name])
        if not isinstance(name, str) or not name.strip() or not isinstance(candidates, list):
            raise ValueError("services 名称或候选服务非法")
        if not candidates or any(
            not isinstance(c, str) or not SERVICE_NAME.fullmatch(c) for c in candidates
        ):
            raise ValueError("services 名称或候选服务非法")


def load_config():
    config_path = os.getenv("SERVER_CHECK_CONFIG", Path(__file__).with_name("config.json"))
    if not config_path:
        raise ValueError("SERVER_CHECK_CONFIG 路径不能为空")
    try:
        with open(config_path, encoding="utf-8") as f:
            override = json.load(f)
    except FileNotFoundError:
        print_warning(f"未找到巡检配置文件，将使用内置默认配置：{config_path}")
        return DEFAULT_CONFIG
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError(f"巡检配置格式错误（需 UTF-8 JSON）：{config_path}") from exc
    except OSError as exc:
        raise ValueError(f"读取巡检配置失败：{config_path}（{type(exc).__name__}）") from exc
    if not isinstance(override, dict) or override.keys() - DEFAULT_CONFIG.keys():
        raise ValueError("巡检配置必须为仅含支持字段的 JSON 对象")
    config = _merge_config(DEFAULT_CONFIG, override)
    _validate_config(config)
    return config

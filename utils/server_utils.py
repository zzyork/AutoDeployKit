import ipaddress

def is_valid_ip(ip_str: str) -> bool:
    try:
        ipaddress.ip_address(ip_str)
        return True
    except ValueError:
        return False


def tcp_port(value: str | int) -> int:
    text = str(value)
    if not text.isascii() or not text.isdigit() or len(text) > 5 or not 1 <= int(text) <= 65535:
        raise ValueError('端口必须是 1 至 65535 的整数')
    return int(text)


def listen_query(port: str | int, *, process: bool = False) -> str:
    flags = '-ltnp' if process else '-ltn'
    return f"ss -H {flags} 'sport = :{tcp_port(port)}'"

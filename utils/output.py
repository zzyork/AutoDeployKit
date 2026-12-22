import datetime
import re
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager

from colorama import init, Fore, Style

init(autoreset=True)
LOG_FILE = "output.log"
_output_state = threading.local()
_output_lock = threading.Lock()
_sensitive = re.compile(
    r'密码|口令|密钥|私钥|令牌|pass(?:[ _-]?(?:word|wd|phrase))|(?:^|[^a-z])(?:pass|pwd)(?![a-z])|'
    r'secret|token|authorization|bearer|identified\s+by|(?:private|access|api|signing|client)[ _-]*key|'
    r'rediscli_auth|credential|://[^/\s]*@|(?:database|db)[ _-]*(?:url|dsn)|connection[ _-]*string|'
    r'(?:^|[^a-z])(?:auth|cookie|dsn|ak|sk)(?![a-z])|(?:mysql|redis-cli)\b.* -a\s|'
    r'AKIA[A-Z0-9]{16}|AKID[0-9a-z]{16,}|LTAI[0-9a-z]{12,}|(?:mysql|mysqldump)\b.* -p\S',
    re.I,
)


def _get_active_buffer() -> list[str] | None:
    return getattr(_output_state, "buffer", None)


def _flush_console(buffer: list[str]) -> None:
    if not buffer:
        return
    with _output_lock:
        sys.stdout.write("".join(buffer))
        sys.stdout.flush()


def _write_console(formatted_msg: str) -> None:
    buffer = _get_active_buffer()
    if buffer is not None:
        buffer.append(f"{formatted_msg}\n")
        return
    with _output_lock:
        print(formatted_msg)


@contextmanager
def buffer_output() -> Iterator[None]:
    buffer = _get_active_buffer()
    if buffer is not None:
        yield
        return

    buffer = []
    _output_state.buffer = buffer
    try:
        yield
    finally:
        try:
            delattr(_output_state, "buffer")
        except AttributeError:
            pass
        _flush_console(buffer)


def log(msg: object) -> None:
    msg = str(msg).strip()
    if _sensitive.search(msg) or '\n' in msg or '\r' in msg or '执行失败：' in msg:
        msg = '[敏感或多行内容已省略]'
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _output_lock, open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"[{timestamp}] {msg}\n")


def _status(msg: object, level: str, prefix: str, log_output: bool) -> None:
    _write_console(f"\n{prefix}{Style.BRIGHT}{msg}{Style.RESET_ALL}")
    if log_output:
        log(f"{level}: {msg}")


def print_info(msg: object, *, log_output: bool = True) -> None:
    """输出信息；敏感运行数据可通过 log_output=False 禁止写日志。"""
    _status(msg, "INFO", "ℹ️  " + Fore.CYAN, log_output)

def print_success(msg: object, *, log_output: bool = True) -> None:
    _status(msg, "SUCCESS", "✅ " + Fore.GREEN, log_output)

def print_warning(msg: object, *, log_output: bool = True) -> None:
    _status(msg, "WARNING", "⚠️  " + Fore.YELLOW, log_output)

def error_count() -> int:
    # 旧菜单操作可能仅调用 print_error 后返回 None。
    return getattr(_output_state, 'errors', 0)


def print_error(msg: object, *, log_output: bool = True) -> None:
    _output_state.errors = error_count() + 1
    _status(msg, "ERROR", "❌ " + Fore.RED, log_output)

def print_header(msg: object) -> None:
    formatted_msg = f"\n{Fore.BLUE}{Style.BRIGHT}{'='*50}{Style.RESET_ALL}"
    formatted_msg += f"\n{Fore.BLUE}{Style.BRIGHT}  {msg}{Style.RESET_ALL}"
    formatted_msg += f"\n{Fore.BLUE}{Style.BRIGHT}{'='*50}{Style.RESET_ALL}\n"
    _write_console(formatted_msg)
    log(f"HEADER: {msg}")

def print_step(msg: object, step_num: int | None = None, total_steps: int | None = None) -> None:
    if step_num and total_steps:
        prefix = f"📍 步骤 {step_num}/{total_steps}"
    else:
        prefix = "📍"
    formatted_msg = f"\n{prefix} {Fore.MAGENTA}{Style.BRIGHT}{msg}{Style.RESET_ALL}"
    _write_console(formatted_msg)
    log(f"STEP: {msg}")

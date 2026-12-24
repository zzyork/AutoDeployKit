import posixpath
import re
import shlex

from utils.ssh_utils import run_command_live, run_command
from utils.output import print_info, print_success, print_warning, print_error
from utils.choice import confirm_yes_no
from colorama import Fore

VG_NAME = "vg_data"
LV_NAME = "lv_data"


def check_disk_status(client):
    """查看磁盘状态；缺少 smartctl 时经确认尝试安装。"""
    success = True
    for title, command in (
        ("块设备及挂载", "lsblk -o NAME,TYPE,SIZE,FSTYPE,MOUNTPOINT"),
        ("文件系统空间", "df -hT"),
    ):
        print_info(title)
        output, error, status = run_command(client, command)
        if status == 0:
            print(output or "无数据")
        else:
            print_error(f"获取失败：{error or output or f'退出码 {status}'}")
            success = False

    output, error, status = run_command(client, "lsblk -dn -o NAME,TYPE")
    if status != 0:
        print_error(f"无法获取磁盘列表：{error or output or f'退出码 {status}'}")
        return False
    disks = [row[0] for line in output.splitlines() if len(row := line.split()) == 2
             and row[1] == "disk" and re.fullmatch(r"[A-Za-z0-9_.-]+", row[0])]
    if not disks:
        print_warning("未发现可检查的磁盘设备")
        return success
    # ponytail: 仅预先排除明确的 VirtIO 块设备；其他设备交给 smartctl 查询能力。
    for disk in disks:
        if re.fullmatch(r"vd[a-z]+", disk):
            print_info(f"/dev/{disk}：VirtIO 虚拟磁盘不提供底层物理盘 SMART，跳过 SMART 检查；请通过宿主机或云平台检查")
    disks = [disk for disk in disks if not re.fullmatch(r"vd[a-z]+", disk)]
    if not disks:
        return success
    output, error, status = run_command(client, "command -v smartctl")
    if status not in (0, 1):
        print_error(f"无法检测 smartctl，跳过 SMART：{error or output or f'退出码 {status}'}")
        return False
    if status == 1:
        print_warning("当前服务器缺少 smartctl，需要安装 smartmontools")
        for manager in ("dnf", "yum"):
            output, error, status = run_command(client, f"command -v {manager}")
            if status == 0:
                break
            if status != 1:
                print_error(f"无法检测 {manager}，跳过 SMART：{error or output or f'退出码 {status}'}")
                return False
        else:
            print_warning("未找到 dnf 或 yum，无法安装 smartmontools，跳过 SMART")
            return success
        command = f"{manager} install -y smartmontools"
        print_info(f"将在当前服务器安装 smartmontools 及其依赖，使用现有软件源；完整命令：{command}")
        if not confirm_yes_no("是否执行上述安装命令？", default=False):
            print_warning("已取消安装，跳过 SMART 检查")
            return success
        _, status = run_command_live(client, command)
        if status != 0:
            print_error(f"安装 smartmontools 失败，退出码 {status}，跳过 SMART")
            return False
        output, error, status = run_command(client, "command -v smartctl")
        if status != 0:
            print_error(f"安装后仍无法找到 smartctl，跳过 SMART：{error or output or f'退出码 {status}'}")
            return False
    print_info("SMART 健康信息（虚拟磁盘或 RAID 控制器可能不支持透传）")
    for disk in disks:
        print_info(f"/dev/{disk}")
        device = shlex.quote('/dev/' + disk)
        output, error, status = run_command(client, f"smartctl -i {device}")
        info = output + "\n" + error
        if re.search(r"SMART support is:\s*(?:Unavailable|Unsupported)|device lacks SMART capability", info, re.IGNORECASE):
            print_info("设备不支持或未透传 SMART，跳过健康检查；请通过宿主机或控制器检查物理盘")
            continue
        # smartctl 位 0/1 表示参数或设备访问失败；健康异常位不能作为“不支持”跳过。
        if status & 3:
            print_error(f"无法确认设备的 SMART 支持情况，跳过健康检查（退出码 {status}）：{error or output}")
            success = False
            continue
        output, error, status = run_command(client, f"smartctl -H {device}")
        if output:
            print(output)
        if error:
            print_warning(error)
        if status:
            print_error(f"SMART 检查未完全成功，退出码 {status}；请结合输出判断健康异常、权限不足或设备不支持")
            success = False
    return success


def get_partition_path(disk, partition_number=1):
    """返回 Linux 分区路径，兼容 /dev/sdb1 与 /dev/nvme0n1p1 这两类命名。"""
    disk_name = disk.rsplit("/", 1)[-1]
    separator = "p" if disk_name[-1:].isdigit() else ""
    return f"{disk}{separator}{partition_number}"


def validate_mount_point(mount_point):
    if not isinstance(mount_point, str) or not re.fullmatch(r"(?:/[\w.-]+)+", mount_point):
        return False
    parts = mount_point.split('/')[1:]
    protected = {"bin", "boot", "dev", "etc", "home", "lib", "lib32", "lib64", "proc", "root",
                 "run", "sbin", "sys", "tmp", "usr", "var", "lost+found"}
    return (parts[0] not in protected and mount_point not in {"/opt", "/srv", "/mnt", "/media"}
            and not {".", ".."}.intersection(parts)
            and len(mount_point.encode()) < 4096 and all(len(part.encode()) <= 255 for part in parts))


def _probe(client, command):
    out, err, status = run_command(client, command)
    if status != 0 or err != "" or not isinstance(out, str):
        raise ValueError(f"无法确认状态: {command}")
    return out.strip()


def lvm_name_exists(client):
    # LV 名称仅在卷组内唯一。
    names = _probe(client, "vgs --noheadings -o vg_name").splitlines()
    if any(not re.fullmatch(r"[\w+.-]+", name.strip()) for name in names):
        raise ValueError("卷组列表异常")
    return VG_NAME in (name.strip() for name in names)


def is_disk_in_use(client, disk_path):
    """True 已占用，False 未发现占用，检测异常抛错阻止写入。"""
    if not re.fullmatch(r"/dev/(?!loop|sr|ram|fd)[a-zA-Z0-9_-]+", disk_path):
        raise ValueError("磁盘路径异常")
    rows = _probe(client, f"lsblk -nrpo NAME,TYPE,RO,MOUNTPOINT {disk_path}").splitlines()
    if not rows or rows[0].split()[:2] != [disk_path, "disk"]:
        raise ValueError("无法识别整盘")
    if len(rows) > 1 or rows[0].split()[2:] != ["0"]:
        return True
    for cmd in ("pvs --noheadings -o pv_name", "swapon --noheadings --raw --show=NAME"):
        for path in _probe(client, cmd).splitlines():
            if not path.strip().startswith("/"):
                raise ValueError(f"设备列表异常: {cmd}")
            if path.strip() == disk_path:
                return True
    # wipefs 只列出签名，空盘退出码为 0，涵盖 RAID、分区表和文件系统。
    return bool(_probe(client, f"wipefs --no-act --noheadings --output TYPE {disk_path}"))


def list_unmounted_disks(client):
    disks = []
    for row in _probe(client, "lsblk -dnro NAME,TYPE").splitlines():
        name, kind = row.split()
        if kind == "disk" and not name.startswith(("loop", "sr", "ram", "fd")):
            disk = f"/dev/{name}"
            if not is_disk_in_use(client, disk):
                disks.append(disk)
    return disks


def _check_mount(client, path):
    if not validate_mount_point(path) or _probe(client, f"realpath -m {path}") != path:
        raise ValueError("挂载路径无效或包含符号链接")
    mounts = _probe(client, "findmnt -rn -o TARGET").splitlines()
    if '/' not in mounts or any(not target.startswith('/') for target in mounts):
        raise ValueError("无法确认现有挂载状态")
    if any(target == path or target.startswith(path + '/') for target in mounts):
        raise ValueError("挂载点已使用")
    for line in _probe(client, "cat /etc/fstab").splitlines():
        fields = line.partition("#")[0].split()
        if not fields:
            continue
        if (not 4 <= len(fields) <= 6 or any(not value.isdecimal() for value in fields[4:])
                or (not fields[1].startswith('/') and fields[1] not in ('none', 'swap'))):
            raise ValueError("无法解析 fstab")
        target = posixpath.normpath('/' + fields[1].lstrip('/'))
        if (target == path or target.startswith(path + '/') or fields[0] in (
                f"/dev/{VG_NAME}/{LV_NAME}", f"/dev/mapper/{VG_NAME}-{LV_NAME}")):
            raise ValueError("挂载点已在 fstab 中登记")
    parent = path.rpartition('/')[0] or '/'
    _probe(client, f"test -d {parent}")
    _probe(client, f"test -w {parent}")
    _probe(client, f"test -x {parent}")
    out, err, status = run_command(client, f"test -e {path}")
    if status not in (0, 1) or err != "" or out != "":
        raise ValueError("无法检测挂载目录")
    if status == 1:
        name = posixpath.basename(path)
        if _probe(client, f"find {parent} -mindepth 1 -maxdepth 1 -name {name} -print -quit"):
            raise ValueError("无法确认挂载目录不存在")
    else:
        _probe(client, f"test -d {path}")
        if _probe(client, f"find {path} -mindepth 1 -maxdepth 1 -print -quit"):
            raise ValueError("挂载目录非空")


def create_lvm_and_mount(client, disk):
    try:
        if is_disk_in_use(client, disk):
            raise ValueError(f"磁盘 {disk} 已使用")
        identity = f"lsblk -bdnro MAJ:MIN,SIZE,SERIAL,WWN {disk}"
        device = _probe(client, identity)
        if not re.fullmatch(r"\d+:\d+\s+[1-9]\d*(?: .*?)?", device):
            raise ValueError("磁盘标识异常")
        partition = get_partition_path(disk)
        volume = f"/dev/{VG_NAME}/{LV_NAME}"
        commands = [
            f"parted -s {disk} mklabel gpt",
            f"parted -s {disk} mkpart primary 0% 100%",
            f"partprobe {disk}",
            f"pvcreate {partition}",
            f"vgcreate {VG_NAME} {partition}",
            f"lvcreate -n {LV_NAME} -l 100%FREE {VG_NAME}",
            f"mkfs.xfs {volume}",
        ]
        path = None
        if confirm_yes_no("格式化后是否挂载？", default=False):
            path = input("请输入挂载点(/data): ").strip() or "/data"
            _check_mount(client, path)
            commands.extend([f"mkdir -p {path}", f"mount {volume} {path}"])
        auto = path and confirm_yes_no("是否开机自动挂载？", default=False)
        for tool in dict.fromkeys(cmd.split()[0] for cmd in commands):
            if not _probe(client, f"command -v {tool}"):
                raise ValueError(f"缺少 {tool}")
        if auto:
            _probe(client, "test -w /etc/fstab")
            if not _probe(client, "command -v tee"):
                raise ValueError("缺少 tee")
        print_warning(f"{disk} ({device}) 将清空全部数据，包括无法识别的裸数据")
        print_info("\n".join(commands))
        if auto:
            line = f"{volume} {path} xfs defaults 0 0"
            print_info(f"tee -a /etc/fstab 追加 {line}")
        if not confirm_yes_no("确认清盘并执行以上操作？", default=False):
            return
        if path:
            _check_mount(client, path)
        if lvm_name_exists(client) or is_disk_in_use(client, disk) or _probe(client, identity) != device:
            raise ValueError("卷组已存在、磁盘占用或设备发生变化")
        for cmd in commands:
            if cmd.startswith("mount "):
                _check_mount(client, path)
            _, status = run_command_live(client, cmd)
            if status != 0:
                raise ValueError(f"执行失败: {cmd}，请检查已完成的步骤")
        if auto:
            out, err, status = run_command(client, "tee -a /etc/fstab", stdin_text=f"\n{line}\n")
            if status != 0 or err or out != line or line not in _probe(client, "cat /etc/fstab").splitlines():
                raise ValueError("写入 /etc/fstab 失败")
        print_success(f"{disk} 已创建 LVM" + (f" 并挂载到 {path}" if path else ""))
    except Exception as exc:
        print_error(f"初始化中止: {exc}")
        return False


def manage_disk_partition(client):
    print(Fore.BLUE + "\n=== 磁盘分区与挂载配置 ===")

    try:
        unmounted_disks = list_unmounted_disks(client)
    except Exception as exc:
        print_error(f"检测中止: {exc}")
        return False
    if not unmounted_disks:
        print_warning("未找到可用的未挂载磁盘")
        return

    print_info("检测到以下未挂载磁盘：")
    for i, d in enumerate(unmounted_disks, 1):
        print(f"{i}. {d}")

    choice = input(Fore.MAGENTA + f"\n请选择要使用的磁盘编号（1-{len(unmounted_disks)}），或按 Enter 跳过: ").strip()
    if not choice or not choice.isdigit() or not (1 <= int(choice) <= len(unmounted_disks)):
        print_warning("取消磁盘挂载配置")
        return

    disk = unmounted_disks[int(choice) - 1]
    return create_lvm_and_mount(client, disk)

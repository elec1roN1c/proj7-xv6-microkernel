"""Inspect the normal kernel and embedded services in disposable build trees."""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from footprint import ROOT, loads


# Local definitions, then references from the role object before linking usys.o.
ROLES = {
    "svcfs": ("scan_root scan_ext2 scan_fat32 read_file",
              "fs_read_block fs_write_request ipc_recv ipc_reply"),
    "svcblock": ("bounce used_seen", "dev_map dev_kick dev_wait dev_ack ipc_recv ipc_reply"),
    "svcconsole": ("poll_rx drain_output", "console_input console_readlog console_ctrl"),
    "svcsuper": ("", "svc_event svc_restart pause"),
    "svcprobe": ("cookie echoes", "ipc_recv ipc_reply"),
}


def inspect(arch, tool, work):
    src = work / "src"
    shutil.copytree(ROOT / "src", src)
    check = work / "tests/release/inspect.sh"
    check.parent.mkdir(parents=True)
    shutil.copyfile(Path(__file__).with_name("inspect.sh"), check)
    print("ARCH", arch, flush=True)
    subprocess.run(["make", "-s", "clean"], cwd=src, check=True)
    subprocess.run(["make", "-s", "-j4", "ARCH=" + arch, "kernel/kernel"], cwd=src, check=True)
    subprocess.run(["bash", check, arch], check=True)

    def symbols(path, option):
        lines = subprocess.check_output([tool + "nm", option, path], cwd=src, text=True)
        return {line.split()[-1] for line in lines.splitlines()}

    kernel = symbols("kernel/kernel", "--defined-only")
    kept = ("kipc_guarded block_rpc dev_irq_post uartputc_sync vfs_mount bread log_write "
            "xv6_commit_span ext2_commit_span fat32_commit_span")
    if arch == "loongarch":
        kept += " virtio_pci_init virtio_pci_notify"
    missing = set(kept.split()) - kernel
    if missing:
        raise ValueError((arch, "missing kernel definitions", sorted(missing)))
    print("kernel retained:", kept)

    for role, (local, calls) in ROLES.items():
        obj = f"user/{role}.o"
        # Normal user ELFs are stripped. Compare what the loader sees before
        # trusting symbols from the same link with only -s omitted.
        image = work / role
        subprocess.run([tool + "ld", "-z", "max-page-size=16", "--build-id=none",
                        "-T", "user/service.ld", "-o", image, obj, "user/usys.o"], cwd=src, check=True)
        if loads(image.read_bytes()) != loads((src / f"user/_{role}.elf").read_bytes()):
            raise ValueError((arch, role, "relinked LOAD mismatch"))
        linked = symbols(image, "--defined-only")
        refs = symbols(obj, "--undefined-only")
        markers = set(local.split())
        missing = (markers | refs | {"main"}) - linked
        absent = set(calls.split()) - refs
        handlers = {"sys_" + name for name in calls.split()} - kernel
        if missing or absent or handlers or markers & kernel:
            raise ValueError((arch, role, "missing linked", sorted(missing), "missing references",
                              sorted(absent), "missing handlers", sorted(handlers),
                              "also in kernel", sorted(markers & kernel)))
        print(role, "LOAD match | definitions:", "main", *sorted(markers),
              "| references:", *sorted(refs))
    print(arch, "role checks PASS")


if __name__ == "__main__":
    for name, prefix in (("riscv", "riscv64-unknown-elf-"), ("loongarch", "loongarch64-linux-gnu-")):
        with TemporaryDirectory() as folder:
            inspect(name, prefix, Path(folder))

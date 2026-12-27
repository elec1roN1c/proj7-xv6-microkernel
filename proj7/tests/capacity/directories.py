"""One free unit cannot pay for both a new entry and its parent extension."""
import json
from pathlib import Path
import socket
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from baseline_compare.run import counters, request
from capacity.run import command, populate
from journal.run import Guest, copy_disk
from service.fat_snapshot import snapshot_fat
from stream_write.run import mount


def snapshot(disk, out, name):
    with disk.open("rb") as f:
        (out / f"{name}.xv6").write_bytes(f.read(2000*1024))
        (out / f"{name}.ext2").write_bytes(f.read(4096*1024))
    snapshot_fat(disk, out / f"{name}.fat.gz")


def prepare_dirs(arch, src, out, room=False):
    kernel, seed = src / "kernel/kernel", src / "fs.img"
    populate(seed, 21)
    with Guest(arch, kernel, seed, out/"seed.log", cpus=3) as g:
        mount(g, True)
        for dev, groups in enumerate((8, 6, 1), 1):
            command(g, dev, "dirseed")
            for group in range(groups):
                command(g, dev, "pack", group)
            if dev != 3:
                for i in range(24):
                    if b"capacity allocated 0\n" in command(g, dev, "fill", i):
                        break
                else:
                    raise ValueError("volume not full")
            if room:
                command(g, dev, "room")
            print(arch, "seed", dev, flush=True)
    snapshot(seed, out, "seed")


def measured(arch, src, out, kernel, disk, tag, stage, kinds, counts):
    sock = src / f"qmp-{tag}"
    with Guest(arch, kernel, disk, out/f"{tag}.log", cpus=3, qmp=sock) as g:
        mount(g, False)
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect(str(sock))
            with client.makefile("rwb", buffering=0) as stream:
                if "QMP" not in json.loads(stream.readline()):
                    raise ValueError(sock)
                request(stream, "qmp_capabilities")
                for kind in kinds:
                    for dev in ((1, 2) if kind == 1 else (1, 2, 3)):
                        before = counters(stream)
                        command(g, dev, stage, kind)
                        after = counters(stream)
                        key = tag if len(kinds) == 1 else f"{tag}{kind}"
                        counts[f"{key}-{dev}"] = before, after
                        print(arch, tag, dev, "writes", after["wr_operations"]-before["wr_operations"],
                              flush=True)
                        (out/"counts.json").write_text(json.dumps(counts, indent=2)+"\n")
    snapshot(disk, out, tag)


def exercise_dirs(arch, src, out):
    kernel, seed, disk = src / "kernel/kernel", src / "fs.img", src / "test.img"
    prepare_dirs(arch, src, out)
    counts = {}
    for kind in (1, 2, 3):
        for stage in ("deny", "expand", "verify"):
            tag = f"{stage}{kind}"
            if stage != "verify":
                copy_disk(seed, disk)
            measured(arch, src, out, kernel, disk, tag, stage, (kind,), counts)

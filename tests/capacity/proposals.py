"""Use the same released space, changing only the decision inside svcfs."""
import hashlib
from pathlib import Path
import subprocess

from capacity.directories import measured, prepare_dirs
from journal.run import copy_disk

# Inserted only in the extracted test service. A stale target is the
# current parent's live first data block, not an out-of-bounds address.
POLICIES = {
    "default": "",
    "swap": """
    if(dev == FAT32DEV){
      uint tmp = id;
      id = blocks;
      blocks = tmp;
    } else {
      blocks = (blocks & 0xffff0000UL) | (blocks >> 32) | ((uint64)(ushort)blocks << 32);
    }""",
    "omit": "blocks = 0;",
    "alias": """
    if(dev == FAT32DEV)
      blocks = id;
    else
      blocks = (uint)blocks | ((uint64)(ushort)blocks << 32);""",
    "extra": "blocks |= 1UL << 48;",
    "stale": """
    uint live;
    if(dev == ROOTDEV){
      struct dinode *dp = root_inode(parent);
      if(!dp)
        return 0;
      live = dp->addrs[0];
    } else if(dev == EXT2DEV){
      uint limit, bitmap;
      int pos = ext2_inode(parent, 0x4000, &limit, &bitmap);
      if(pos < 0)
        return 0;
      live = disk_u32(pos + 40);
    } else
      live = parent;
    blocks = dev == FAT32DEV ? live : (blocks & ~0xffffUL) | live;""",
}


def exercise_proposals(arch, src, out):
    prepare_dirs(arch, src, out, room=True)
    service = src / "user/svcfs.c"
    original = service.read_text()
    marker = "    svc_dir_pack(m->args, blocks);"
    if original.count(marker) != 1:
        raise ValueError(marker)
    disk = src/"test.img"
    counts = {}
    for mode, change in POLICIES.items():
        if change:
            service.write_text(original.replace(marker, change + "\n" + marker))
        with (out/"build.log").open("ab") as log:
            subprocess.run(["make", "-j4", "-f", "Makefile", "-f", str(Path(__file__).with_name("test.mk")),
                            f"ARCH={arch}", "kernel/kernel-plans"], cwd=src, check=True,
                           stdout=log, stderr=subprocess.STDOUT)
        objects = sorted((src/"kernel").rglob("*.o")) + sorted((src/"user").glob("_svc*.elf"))
        with (out/f"{mode}.sha256").open("w") as record:
            for file in objects:
                print(hashlib.sha256(file.read_bytes()).hexdigest(), file.relative_to(src), file=record)
            for kinds in (((1,), (2,), (3,)) if mode in ("default", "swap") else ((1, 2, 3),)):
                tag = mode + (str(kinds[0]) if len(kinds) == 1 else "")
                copy_disk(src/"fs.img", disk)
                print(hashlib.sha256(disk.read_bytes()).hexdigest(), tag+".img", file=record)
                accepted = len(kinds) == 1
                measured(arch, src, out, src/"kernel/kernel-plans", disk, tag,
                         "accept" if accepted else "deny", kinds, counts)
                if accepted:
                    measured(arch, src, out, src/"kernel/kernel", disk, "cold-"+tag, "verify", kinds, counts)

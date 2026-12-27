"""Check ownership on the stopped xv6 and FAT32 test volumes."""
from struct import unpack_from

from stream_write.audit import require


def root_allocation(disk):
    size, data, nodes, _, _, itable, bitmap = unpack_from("<7I", disk, 1028)
    require(len(disk) == size * 1024 and nodes == 200, "xv6 volume")
    owned = set(range(size - data))
    for i in range(1, nodes):
        kind, links, length, *addr = unpack_from("<H4xHI13I", disk, itable*1024 + i*64)
        if not kind:
            continue
        require(links, f"xv6 unlinked inode {i}")
        indirect = addr.pop()
        if indirect:
            addr.extend(unpack_from("<256I", disk, indirect*1024))
        blocks = [n for n in addr if n]
        require(len(blocks) == (length + 1023)//1024, f"xv6 size of inode {i}")
        if indirect:
            blocks.append(indirect)
        for n in blocks:
            require(n < size and n not in owned, f"xv6 invalid or reused block {n}")
            owned.add(n)
    marked = {b for b in range(size) if disk[bitmap*1024 + b//8] & (1 << (b % 8))}
    require(owned == marked, "xv6 block ownership differs from allocation bitmap")


def fat_allocation(fat):
    # mkfat32 reserves one cluster each for the root and two LFN fixtures.
    # Test names fit in the root, including their one-cluster empty files.
    start = fat.start
    other = (start + fat.fat) // 2
    require(fat.data[fat.fat:other] == fat.data[other:start], "FAT copies disagree")
    links = unpack_from(f"<{(len(fat.data)-start)//512}I", fat.data, fat.fat + 8)
    require(links[0] >= 0x0ffffff8, "unexpected FAT32 root extension")
    owned = {2}
    for pos in range(start, start + 512, 32):
        if fat.data[pos] in (0, 0xe5) or fat.data[pos+11] == 0x0f:
            continue
        hi, lo, size = unpack_from("<H4xHI", fat.data, pos+20)
        cluster = hi << 16 | lo
        for _ in range(max(1, (size+511)//512)):
            require(2 <= cluster < len(links) + 2 and cluster not in owned,
                    f"FAT32 invalid or shared cluster {cluster}")
            owned.add(cluster)
            cluster = links[cluster-2] & 0x0fffffff
        require(cluster >= 0x0ffffff8, "FAT32 size and chain length disagree")
    require(owned == {i for i, link in enumerate(links, 2) if link}, "FAT32 lost cluster")

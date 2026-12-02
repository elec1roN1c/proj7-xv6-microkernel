import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import sys

sys.path.insert(0, '/input/tests/journal')
from run import Guest

arch = sys.argv[1]
out = Path('/out') / arch
root = Path('/tmp/src')
disk = root / 'fs.img'
kernel = root / 'kernel/kernel'

def stamp():
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec='milliseconds')

def guest_command(guest, command):
    output = guest.shell(command).decode().replace('\r', '')
    if any(token in output for token in ('FAIL', 'panic:', 'kerneltrap')):
        raise RuntimeError(output)
    return output

with (out / 'rounds.csv').open('x', newline='') as f, Guest(arch, kernel, disk, out / 'continuity.serial', cpus=3) as g:
    writer = csv.writer(f, lineterminator='\n')
    writer.writerow(['round', 'start_cst', 'end_cst', 'qemu_pid', 'service_pid', 'app_pid', 'heartbeats', 'tail_bytes'])
    g.wait_for(b'\n$ ')
    previous_fs, previous_probe = None, None
    for n in range(1, 4):
        start = stamp()
        svc = guest_command(g, 'svctest')
        assert svc.splitlines().count('svctest: PASS') == 1
        for marker in ['svctest: filesystem read recovered', 'svctest: supervisor restarted', 'svctest: console after restart:']:
            assert marker in svc
        beats = re.findall(r'^svctest: restart (\d+) old=(\d+) new=(\d+) heartbeat=(\d+) via=(exit|kill)$', svc, re.M)
        assert len(beats) == 5
        for index, (seq, old, new, beat, via) in enumerate(beats, 1):
            assert int(seq) == int(beat) == index and old != new
            assert previous_probe is None or previous_probe == old
            assert via == ('kill' if index == 5 else 'exit')
            previous_probe = new
        raw = guest_command(g, 'fswcheck run')
        assert raw.splitlines().count('fswcheck: run PASS') == 1
        app, fs = re.search(r'^fswcheck: begin pid=(\d+) fs=(\d+) ino=\d+$', raw, re.M).groups()
        ret, post = re.search(r'^fswcheck: end ret=(-?\d+) fs=(\d+)$', raw, re.M).groups()
        assert ret == '4' and post == fs and fs != previous_fs
        previous_fs = fs
        writer.writerow([n, start, stamp(), g.proc.pid, fs, app, 5, ret])
with Guest(arch, kernel, disk, out / 'reboot.serial', cpus=3) as g:
    g.wait_for(b'\n$ ')
    assert 'fswcheck: check PASS' in guest_command(g, 'fswcheck check')
(out / 'complete.txt').write_text('check_time=' + stamp() + '\nsame-disk reboot=PASS\n')

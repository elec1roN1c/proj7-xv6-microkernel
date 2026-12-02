"""Check the IPC messages recorded during the fswcheck guest command."""

from typing import NamedTuple

READ_INODE = 1
WRITE, STATUS, ACK = 0x4602, 0x4603, 0x4604


def require(ok, message):
    if not ok:
        raise ValueError(message)


def one(events, label):
    require(len(events) == 1, f"expected one {label}, found {len(events)}")
    return events[0]


class Event(NamedTuple):
    line: int
    kind: str
    fields: dict

    def matches(self, kind, **fields):
        return self.kind == kind and all(self.fields.get(k) == v for k, v in fields.items())


def parse(output):
    events = []
    for i, line in enumerate(output.splitlines()):
        if line.startswith(("fswtrace: ", "fswcheck: begin ", "fswcheck: end ")):
            _, kind, *args = line.split()
            fields = {}
            for arg in args:
                k, v = arg.split("=")
                require(k not in fields, f"duplicate {k} at line {i+1}")
                fields[k] = int(v)
            keys = {"begin": ("pid", "fs", "ino"), "end": ("ret", "fs"),
                    "enter": ("app", "fs"), "leave": ("app", "fs", "result"),
                    "restart": ("supervisor", "role")}.get(kind, ("app", "fs", "op", "id", "off", "len", "result"))
            require(all(k in fields for k in keys), f"incomplete trace at line {i+1}")
            events.append(Event(i, kind, fields))
    begin = one([e for e in events if e.kind == "begin"], "guest begin")
    end = one([e for e in events if e.kind == "end"], "guest end")
    require(begin.line < end.line and end.fields["ret"] == 4, "incorrect guest write result or order")
    app, old, new, inode = begin.fields["pid"], begin.fields["fs"], end.fields["fs"], begin.fields["ino"]
    require(min(app, old, new, inode) > 0 and app not in (old, new), "invalid guest or service identity")
    return events, begin, end


def check_restart(events, cut, app, old, new):
    r = one([e for e in events if e.matches("restart", role=4)], "FS supervisor approval")
    require(r.line > cut.line and r.fields["supervisor"] > 0 and
            r.fields["supervisor"] not in (app, old, new), "invalid supervisor approval")


def check_trace(output):
    events, begin, end = parse(output)
    app, old, inode = begin.fields["pid"], begin.fields["fs"], begin.fields["ino"]
    new = end.fields["fs"]
    enter = one([e for e in events if e.matches("enter", app=app)], "target syscall entry")
    leave = one([e for e in events if e.matches("leave", app=app)], "target syscall return")
    require(begin.line < enter.line < leave.line < end.line and enter.fields["fs"] == old and
            leave.fields["result"] == 4 and leave.fields["fs"] in (-1, new), "invalid target syscall boundaries")
    require(any(e.line < begin.line and e.matches("recv", fs=old, app=app, op=READ_INODE,
                                                  id=inode, off=0, len=4) for e in events),
            "missing positive control: svcfs did not receive the fixture read")
    inside = [e for e in events if enter.line < e.line < leave.line and e.matches("recv", app=app)]
    if not inside:
        require(old == new and not any(e.matches("cut", app=app) for e in events),
                "unexpected service change without target dispatch")
        return False
    write = inside[0]
    require(write.matches("recv", fs=old, op=WRITE, off=4, len=4),
            f"unexpected dispatch in target syscall: {write.fields}")
    rid = write.fields["id"]
    require(rid >> 32 > 0 and rid & 0xffffffff, f"invalid WRITE id {rid}")
    if any(e.line > write.line and e.matches("reply", app=app, fs=old, id=rid, op=-1) for e in events):
        raise ValueError(f"svcfs PID {old} rejected WRITE {rid:#x} (IPC_OP_ERROR); the app returned 4")
    require(new != old, f"svcfs PID {old} received WRITE {rid:#x} without a service replacement")
    # The request id belongs to the open description. Count every use, including
    # a replay carrying a different sender, length, offset or return value.
    messages = [e for e in events if e.kind in ("recv", "cut", "reply") and e.fields["id"] == rid]
    expected = [("recv", WRITE, old), ("cut", WRITE, old), ("recv", STATUS, new),
                ("reply", STATUS, new), ("recv", ACK, new), ("reply", ACK, new)]
    require(len(messages) == len(expected), "missing or repeated message for original write id")
    for event, (kind, op, fs) in zip(messages, expected):
        require(event.matches(kind, op=op, fs=fs, app=app, off=4, len=4),
                f"wrong original request message: {event}")
        if kind != "recv" or op == ACK:
            require(event.fields["result"] == 4, "invalid completion or ACK result")
    _, cut, status, _, ack, _ = messages
    require(enter.line < write.line < cut.line < status.line < leave.line,
            "original writer returned before the replacement received STATUS")
    check_restart(events, cut, app, old, new)
    alias = one([e for e in events if e.matches("recv", app=app, op=WRITE, off=8, len=1)], "alias WRITE")
    require(alias.line > end.line and alias.line > messages[-1].line and alias.fields["fs"] == new and
            alias.fields["id"] > rid and alias.fields["id"] >> 32 == rid >> 32, "invalid alias WRITE")
    alias_io = [e for e in events if e.kind in ("recv", "reply") and
                e.fields["id"] == alias.fields["id"] and e.fields["op"] == WRITE]
    require(len(alias_io) == 2 and alias_io[0] == alias and
            alias_io[1].matches("reply", fs=new, app=app, off=8, len=1, result=1),
            "alias WRITE requires a single matching one-byte reply from the replacement")
    requests = [e for e in events if enter.line < e.line <= alias.line and e.matches("recv", app=app)]
    require(requests == [write, status, ack, alias], "unexpected request from the tested caller")
    return True


def check_read_control(output):
    events, begin, end = parse(output)
    app, new, inode = begin.fields["pid"], begin.fields["fs"], begin.fields["ino"]
    target = dict(app=app, op=READ_INODE, id=inode, off=0, len=4)
    cut = one([e for e in events if e.matches("cut-read", app=app)], "read reply cut")
    old = cut.fields["fs"]
    require(old > 0 and old not in (app, new) and cut.matches("cut-read", **target) and
            new == end.fields["fs"], "read fault did not produce the expected FS replacement")
    reads = [e for e in events if e.matches("recv", **target)]
    require([e.fields["fs"] for e in reads] == [old, new], "missing or duplicate control read")
    first, retry = reads
    require(first.line < cut.line < retry.line < begin.line, "fixture read did not retry before returning")
    while_reading = [e for e in events if first.line <= e.line < begin.line and e.matches("recv", app=app)]
    require(while_reading == reads, "unexpected request while retrying the fixture read")
    replies = [e for e in events if e.matches("reply", **target)]
    reply = one(replies, "completed fixture read")
    require(reply.fields["fs"] == new and reply.line > retry.line, "wrong source of successful read reply")
    check_restart(events, cut, app, old, new)
    return True

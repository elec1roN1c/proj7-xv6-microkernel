"""Synthetic event sequences for the acceptance parser; these do not run xv6."""

import unittest

from fs_write_trace import ACK, READ_INODE, STATUS, WRITE, check_read_control, check_read_isolation, check_service_status, check_trace


APP, OLD, NEW, INODE = 7, 5, 9, 44
RID = (1 << 32) + 2


def ipc(kind, op, fs=OLD, app=APP, rid=RID, off=4, n=4, result=0):
    return (f"fswtrace: {kind} fs={fs} app={app} op={op} id={rid} "
            f"off={off} len={n} result={result}")


def begin(fs):
    return f"fswcheck: begin pid={APP} fs={fs} ino={INODE}"


def end(fs):
    return f"fswcheck: end ret=4 fs={fs}"


def fixture_read(kind, fs):
    return ipc(kind, READ_INODE, fs=fs, rid=INODE, off=0)


ENTER = f"fswtrace: enter app={APP} fs={OLD}"
LEAVE = f"fswtrace: leave app={APP} fs={NEW} result=4"
SUPERVISE = "fswtrace: restart supervisor=3 role=4"
TAIL = ipc("recv", WRITE, result=INODE)
CUT = ipc("cut", WRITE, result=4)
QUERY = ipc("recv", STATUS, fs=NEW)
CONFIRMED = ipc("reply", STATUS, fs=NEW, result=4)
RECEIVED_ACK = ipc("recv", ACK, fs=NEW, result=4)
ACKED = ipc("reply", ACK, fs=NEW, result=4)
ALIAS = ipc("recv", WRITE, fs=NEW, rid=RID+1, off=8, n=1, result=INODE)
ALIAS_WRITTEN = ipc("reply", WRITE, fs=NEW, rid=RID+1, off=8, n=1, result=1)

RECOVERY = [fixture_read("recv", OLD), begin(OLD), ENTER, TAIL, CUT, QUERY, SUPERVISE, CONFIRMED,
            RECEIVED_ACK, ACKED, LEAVE, end(NEW), ALIAS, ALIAS_WRITTEN]
CONTROL = [fixture_read("recv", OLD), fixture_read("cut-read", OLD), fixture_read("recv", NEW),
           SUPERVISE, begin(NEW), fixture_read("reply", NEW), end(NEW)]

NONCES = (123, 4294967295)
READY = "fswsnap: ready"
FIRST = f"fswiso: challenge fs={OLD} probe=4 nonce={NONCES[0]}"
ANSWER1 = f"fswiso: answer fs={OLD} probe=4 nonce={NONCES[0]} count=37"
SECOND = f"fswiso: challenge fs={OLD} probe=4 nonce={NONCES[1]}"
ANSWER2 = f"fswiso: answer fs={OLD} probe=4 nonce={NONCES[1]} count=38"
RELEASE = f"fswiso: release fs={OLD}"
WINDOW = [READY, FIRST, ANSWER1, SECOND, ANSWER2, RELEASE]
ISOLATION = CONTROL[:2] + WINDOW + CONTROL[2:]


class WriteTraceTests(unittest.TestCase):
    def test_user_receipt_decision(self):
        tag = f" token={(1 << 63) + 17}"
        read = f"fswtrace: status-read fs={NEW} app={APP} id={RID} dev=1 block=1 rc=0" + tag
        lines = [begin(OLD), QUERY + tag, read, CONFIRMED + tag, end(NEW)]
        check_service_status("\n".join(lines))
        for wrong in ("", read + "\n" + read, read.replace("dev=1", "dev=2"),
                      read.replace("block=1", "block=2"), read.replace("rc=0", "rc=-1"),
                      read.replace(tag, " token=3"), read.replace(tag, f" token={(1 << 63) + 18}"),
                      read.replace(f"fs={NEW}", f"fs={OLD}"), read.replace(f"id={RID}", "id=2")):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                check_service_status("\n".join(lines).replace(read, wrong))

    def test_other_app_and_late_ack_do_not_look_like_replays(self):
        lines = RECOVERY.copy()
        lines.insert(lines.index(QUERY), ipc("recv", WRITE, app=27, rid=(2 << 32) + 2))
        lines.remove(ACKED)
        lines.insert(lines.index(ALIAS), ACKED)
        self.assertTrue(check_trace("\n".join(lines)))

    def test_positive_read_and_no_target_dispatch_is_the_baseline(self):
        plain = [fixture_read("recv", OLD), begin(OLD), ENTER, fixture_read("reply", OLD),
                 f"fswtrace: leave app={APP} fs={OLD} result=4", end(OLD)]
        self.assertFalse(check_trace("\n".join(plain)))
        for wrong in (ipc("recv", WRITE, off=3), ipc("recv", 67)):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                check_trace("\n".join(plain[:3] + [wrong] + plain[3:]))

    def test_rejected_write_with_kernel_fallback_gets_a_distinct_error(self):
        fallback = [fixture_read("recv", OLD), begin(OLD), ENTER, TAIL, ipc("reply", -1),
                    f"fswtrace: leave app={APP} fs={OLD} result=4", end(OLD)]
        with self.assertRaisesRegex(ValueError, "rejected WRITE 0x100000002"):
            check_trace("\n".join(fallback))

    def test_ambiguous_or_inconsistent_recovery_is_rejected(self):
        changes = [
            (CUT, [CUT, ipc("recv", WRITE, fs=NEW, off=8)]),
            (CUT, [CUT, ipc("recv", WRITE, fs=NEW, app=21)]),
            (QUERY, [ipc("recv", STATUS, fs=OLD)]),
            (QUERY, [ipc("recv", STATUS, fs=NEW, rid=RID+5), QUERY]),
            (CONFIRMED, [ipc("reply", STATUS, fs=NEW, result=3)]),
            (RECEIVED_ACK, []),
            (SUPERVISE, ["fswtrace: restart supervisor=9 role=4"]),
            (ALIAS, [ipc("recv", WRITE, fs=NEW, rid=(2 << 32)+3, off=8, n=1)]),
        ]
        for original, replacement in changes:
            with self.subTest(original=original, replacement=replacement), self.assertRaises(ValueError):
                pos = RECOVERY.index(original)
                check_trace("\n".join(RECOVERY[:pos] + replacement + RECOVERY[pos+1:]))

    def test_status_after_syscall_returns_is_rejected(self):
        late = RECOVERY.copy()
        late.remove(LEAVE)
        late.insert(late.index(QUERY), LEAVE)
        with self.assertRaises(ValueError):
            check_trace("\n".join(late))

    def test_alias_needs_its_successful_write_reply(self):
        bad = [
            [], [ipc("reply", WRITE, fs=NEW, rid=RID+1, off=8, n=1, result=-1)],
            [ipc("reply", WRITE, fs=OLD, rid=RID+1, off=8, n=1, result=1)],
            [ipc("reply", WRITE, fs=NEW, app=21, rid=RID+1, off=8, n=1, result=1)],
            [ipc("reply", WRITE, fs=NEW, rid=RID+2, off=8, n=1, result=1)],
            [ALIAS_WRITTEN, ALIAS_WRITTEN],
        ]
        for replies in bad:
            with self.subTest(replies=replies), self.assertRaisesRegex(ValueError, "alias WRITE"):
                check_trace("\n".join(RECOVERY[:-1] + replies))
        with self.assertRaisesRegex(ValueError, "alias WRITE"):
            check_trace("\n".join(RECOVERY[:-2] + [ALIAS_WRITTEN, ALIAS]))
        # Independent traffic may be logged while the replying service is scheduled out.
        other = ipc("reply", WRITE, fs=NEW, app=27, rid=(2 << 32)+3, off=8, n=1, result=1)
        self.assertTrue(check_trace("\n".join(RECOVERY[:-1] + [other, ALIAS_WRITTEN])))

    def test_read_control_requires_supervised_retry_of_the_same_read(self):
        self.assertTrue(check_read_control("\n".join(CONTROL)))
        retry = fixture_read("recv", NEW)
        for wrong in (fixture_read("recv", OLD), ipc("recv", READ_INODE, fs=NEW, rid=INODE+1, off=0),
                      ipc("recv", READ_INODE, fs=NEW, app=21, rid=INODE, off=0)):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                check_read_control("\n".join(x if x != retry else wrong for x in CONTROL))
        with self.assertRaises(ValueError):
            check_read_control("\n".join(x for x in CONTROL if x != SUPERVISE))

    def test_probe_is_live_while_the_same_read_is_parked(self):
        self.assertTrue(check_read_isolation("\n".join(ISOLATION), NONCES))
        # The new server can receive the retry before its supervisor prints approval.
        alt = ISOLATION.copy()
        alt.remove(SUPERVISE)
        alt.insert(alt.index(RELEASE) + 1, SUPERVISE)
        self.assertTrue(check_read_isolation("\n".join(alt), NONCES))

    def test_probe_evidence_outside_the_read_window_is_rejected(self):
        for lines in (WINDOW + CONTROL, CONTROL + WINDOW,
                      CONTROL[:2] + [FIRST, ANSWER1, READY, SECOND, ANSWER2, RELEASE] + CONTROL[2:],
                      CONTROL[:2] + [READY, FIRST, ANSWER1, SECOND, RELEASE, ANSWER2] + CONTROL[2:],
                      CONTROL[:2] + WINDOW[:-1] + [CONTROL[2], RELEASE] + CONTROL[3:]):
            with self.subTest(lines=lines), self.assertRaises(ValueError):
                check_read_isolation("\n".join(lines), NONCES)

    def test_missing_replayed_or_wrong_probe_answer_is_rejected(self):
        for replacement in ([], [ANSWER2, ANSWER2], [ANSWER1],
                            [ANSWER2.replace("count=38", "count=37")],
                            [ANSWER2.replace("probe=4", "probe=14")],
                            [ANSWER2.replace(f"fs={OLD}", f"fs={NEW}")]):
            index = ISOLATION.index(ANSWER2)
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                check_read_isolation("\n".join(ISOLATION[:index] + replacement + ISOLATION[index+1:]), NONCES)
        for pid in (0, APP, OLD, NEW, 3):
            with self.subTest(pid=pid), self.assertRaises(ValueError):
                check_read_isolation("\n".join(ISOLATION).replace("probe=4", f"probe={pid}"), NONCES)
        for nonces in (NONCES[::-1], (123, 123)):
            with self.subTest(nonces=nonces), self.assertRaises(ValueError):
                check_read_isolation("\n".join(ISOLATION), nonces)


if __name__ == "__main__":
    unittest.main()

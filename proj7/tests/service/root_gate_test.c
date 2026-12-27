// Exercise the production ticket gate with deterministic handoffs at sleep().
#include "../../src/kernel/file.c"

extern int puts(const char *);
extern void exit(int);

static int held, wakes, sleeps;
enum { LAST_READER, WRITER };
static int holder;

static void
check(int ok, const char *message)
{
  if(!ok){
    puts(message);
    exit(1);
  }
}

void
acquire(struct spinlock *lk)
{
  check(lk == &root_io.lock && !held, "bad acquire");
  held = 1;
}

void
release(struct spinlock *lk)
{
  check(lk == &root_io.lock && held, "bad release");
  held = 0;
}

void
wakeup(void *channel)
{
  check(channel == &root_io && held, "wake outside gate lock");
  wakes++;
}

void
sleep(void *channel, struct spinlock *lk)
{
  check(channel == &root_io && ++sleeps <= 3, "gate stalled");
  int previous = wakes;
  release(lk);
  if(holder == LAST_READER){
    root_io_leave(0);
    check(wakes == previous, "woke before last reader");
    root_io_leave(0);
  } else {
    root_io_leave(1);
  }
  check(wakes == previous + 1, "lost handoff");
  acquire(lk);
}

int
main(void)
{
  root_io_enter(0);
  root_io_leave(0);
  check(!wakes && !sleeps, "idle read scanned process table");

  root_io_enter(0);
  root_io_enter(0);
  holder = LAST_READER;
  root_io_enter(1);  // Both readers drain in sleep().
  holder = WRITER;
  root_io_enter(1);  // The first writer hands off to the second.
  root_io_enter(0);  // The final writer must still wake a waiting reader.
  root_io_leave(0);
  check(!held && !root_io.readers && root_io.serving == 2 &&
        root_io.next_writer == 2 && sleeps == 3 && wakes == 3, "unbalanced handoffs");
  puts("root gate: idle, last reader, writer queue and waiting reader PASS");
  return 0;
}

// Based on MIT xv6 rev5 via BUAA HandsoMeOS 41290d3. See src/NOTICE.md.
//
// Console input and output, to the uart.
// Reads are line at a time.
// Implements special input characters:
//   newline -- end of line
//   control-h -- backspace
//   control-u -- kill line
//   control-d -- end of file
//   control-p -- print process list
//

#include <stdarg.h>

#include "types.h"
#include "param.h"
#include "spinlock.h"
#include "sleeplock.h"
#include "fs.h"
#include "file.h"
#include "memlayout.h"
#include "riscv.h"
#include "defs.h"
#include "proc.h"
#include "ipc.h"
#include "svc.h"
#include "dev.h"

#define BACKSPACE 0x100
#define C(x)  ((x)-'@')  // Control-x

// Kernel console output while the user-mode console service owns the
// UART.  printf() must not sleep (it runs in interrupt and lock-held
// contexts), so the ring drops bytes on overflow; write() waits.
#define KLOG_SIZE 4096

static struct {
  struct spinlock lock;
  char buf[KLOG_SIZE];
  uint r, w, drained;
  int lost;
} klog;

extern volatile int panicking; // from printf.c
extern volatile int panicked;  // from printf.c

static int
klog_direct(void)
{
  return panicking || panicked || !dev_ever_owned(DEV_CONSOLE);
}

static void
klog_put(int c)
{
  if(klog_direct()){
    uartputc_sync(c);
    return;
  }
  acquire(&klog.lock);
  if(klog.w - klog.r < KLOG_SIZE)
    klog.buf[klog.w++ % KLOG_SIZE] = c;
  else
    klog.lost++;
  release(&klog.lock);
  // Wake on every append: the service may be masked or busy, and a
  // missed edge here would strand buffered output until the next IRQ.
  dev_klog_post();
}

// Enqueue a short write under one lock so concurrent writers cannot
// interleave its bytes. The UART service still consumes one byte at a time.
static int
klog_put_wait(char *buf, uint n, uint *end)
{
  if(klog_direct()){
    for(uint i = 0; i < n; i++)
      uartputc_sync(buf[i]);
    return 0;
  }
  acquire(&klog.lock);
  while(klog.w - klog.r + n > KLOG_SIZE){
    if(sleepkillable(&klog, &klog.lock) < 0){
      release(&klog.lock);
      return -1;
    }
  }
  for(uint i = 0; i < n; i++)
    klog.buf[klog.w++ % KLOG_SIZE] = buf[i];
  *end = klog.w;
  release(&klog.lock);
  dev_klog_post();
  return 0;
}

//
// send one character to the uart.
// called by printf(), and to echo input characters,
// but not from write().
//
void
consputc(int c)
{
  if(c == BACKSPACE){
    // if the user typed backspace, overwrite with a space.
    klog_put('\b'); klog_put(' '); klog_put('\b');
  } else {
    klog_put(c);
  }
}

struct {
  struct spinlock lock;
  
  // input
#define INPUT_BUF_SIZE 128
  char buf[INPUT_BUF_SIZE];
  uint r;  // Read index
  uint w;  // Write index
  uint e;  // Edit index
} cons;

//
// user write()s to the console go here.
//
int
consolewrite(int user_src, uint64 src, int n)
{
  char buf[64];
  uint end = 0;
  int i = 0;

  while(i < n){
    int nn = sizeof(buf);
    if(nn > n - i)
      nn = n - i;
    if(either_copyin(buf, user_src, src+i, nn) == -1)
      break;
    if(killed(myproc()) || klog_put_wait(buf, nn, &end) < 0)
      return i ? i : -1;
    i += nn;
  }

  if(i == 0 || klog_direct())
    return i;
  // A writer can kill the console as soon as write returns. Wait until
  // the service has come back for more, not just fetched the last byte.
  acquire(&klog.lock);
  while((int)(end - klog.drained) > 0){
    if(sleepkillable(&klog, &klog.lock) < 0)
      break;
  }
  release(&klog.lock);
  return i;
}

//
// user read()s from the console go here.
// copy (up to) a whole input line to dst.
// user_dist indicates whether dst is a user
// or kernel address.
//
int
consoleread(int user_dst, uint64 dst, int n)
{
  uint target;
  int c;
  char cbuf;

  target = n;
  acquire(&cons.lock);
  while(n > 0){
    // wait until interrupt handler has put some
    // input into cons.buffer.
    while(cons.r == cons.w){
      if(killed(myproc())){
        release(&cons.lock);
        return -1;
      }
      sleep(&cons.r, &cons.lock);
    }

    c = cons.buf[cons.r++ % INPUT_BUF_SIZE];

    if(c == C('D')){  // end-of-file
      if(n < target){
        // Save ^D for next time, to make sure
        // caller gets a 0-byte result.
        cons.r--;
      }
      break;
    }

    // copy the input byte to the user-space buffer.
    cbuf = c;
    if(either_copyout(user_dst, dst, &cbuf, 1) == -1)
      break;

    dst++;
    --n;

    if(c == '\n'){
      // a whole line has arrived, return to
      // the user-level read().
      break;
    }
  }
  release(&cons.lock);

  return target - n;
}

//
// the console input interrupt handler.
// uartintr() calls this for input character.
// do erase/kill processing, append to cons.buf,
// wake up consoleread() if a whole line has arrived.
//
void
consoleintr(int c)
{
  acquire(&cons.lock);

  switch(c){
  case C('P'):  // Print process list.
    procdump();
    break;
  case C('U'):  // Kill line.
    while(cons.e != cons.w &&
          cons.buf[(cons.e-1) % INPUT_BUF_SIZE] != '\n'){
      cons.e--;
      consputc(BACKSPACE);
    }
    break;
  case C('H'): // Backspace
  case '\x7f': // Delete key
    if(cons.e != cons.w){
      cons.e--;
      consputc(BACKSPACE);
    }
    break;
  default:
    if(c != 0 && cons.e-cons.r < INPUT_BUF_SIZE){
      c = (c == '\r') ? '\n' : c;

      // echo back to the user.
      consputc(c);

      // store for consumption by consoleread().
      cons.buf[cons.e++ % INPUT_BUF_SIZE] = c;

      if(c == '\n' || c == C('D') || cons.e-cons.r == INPUT_BUF_SIZE){
        // wake up consoleread() if a whole line (or end-of-file)
        // has arrived.
        cons.w = cons.e;
        wakeup(&cons.r);
      }
    }
    break;
  }
  
  release(&cons.lock);
}

// Only the registered console service may drain kernel output, inject
// completed input lines, or request console control actions.
static int
console_service(void)
{
  return svc_lookup(SVC_CONSOLE) == myproc()->pid;
}

uint64
sys_console_readlog(void)
{
  uint64 addr;
  int n, cnt = 0;
  char tmp[256];

  argaddr(0, &addr);
  argint(1, &n);
  if(!console_service() || n <= 0 || !addr)
    return -1;
  if(n > (int)sizeof(tmp))
    n = sizeof(tmp);

  acquire(&klog.lock);
  // svcconsole writes each byte to the UART before its next readlog.
  klog.drained = klog.r;
  while(cnt < n && klog.r != klog.w)
    tmp[cnt++] = klog.buf[klog.r++ % KLOG_SIZE];
  wakeup(&klog);
  release(&klog.lock);

  if(cnt && copyout(myproc()->pagetable, addr, tmp, cnt) < 0)
    return -1;
  return cnt;
}

// Inject a completed input line (including its newline or ^D) into the
// kernel line buffer.  The service has already echoed it.
uint64
sys_console_input(void)
{
  uint64 addr;
  int n;

  argaddr(0, &addr);
  argint(1, &n);
  if(!console_service() || n <= 0 || n > INPUT_BUF_SIZE || !addr)
    return -1;

  char buf[INPUT_BUF_SIZE];
  if(copyin(myproc()->pagetable, buf, addr, n) < 0)
    return -1;

  acquire(&cons.lock);
  int used = 0;
  for(int i = 0; i < n; i++){
    int c = buf[i];
    if(c == 0 || cons.e - cons.r >= INPUT_BUF_SIZE)
      break;
    c = (c == '\r') ? '\n' : c;
    cons.buf[cons.e++ % INPUT_BUF_SIZE] = c;
    used++;
    if(c == '\n' || c == C('D') || cons.e - cons.r == INPUT_BUF_SIZE){
      cons.w = cons.e;
      wakeup(&cons.r);
    }
  }
  release(&cons.lock);
  return used;
}

// Console control keys stay in the kernel: ^P prints the process list.
uint64
sys_console_ctrl(void)
{
  int c;

  argint(0, &c);
  if(!console_service() || c != C('P'))
    return -1;
  procdump();
  return 0;
}

void
consoleinit(void)
{
  initlock(&cons.lock, "cons");
  initlock(&klog.lock, "klog");

  uartinit();

  // connect read and write system calls
  // to consoleread and consolewrite.
  devsw[CONSOLE].read = consoleread;
  devsw[CONSOLE].write = consolewrite;
}

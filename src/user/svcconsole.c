// UART and editing semantics adapted from MIT xv6 rev5 via BUAA HandsoMeOS 41290d3. See src/NOTICE.md.
// User-mode console driver.  The kernel maps the UART register window
// to this service; input, line editing and echo run here.  The kernel
// keeps a bounded output ring (drained here), injects completed lines
// into its line buffer, and keeps a synchronous fallback for panic and
// early boot only.
#include "kernel/types.h"
#include "kernel/dev.h"
#include "kernel/svc.h"
#include "user/user.h"

#define RHR 0
#define THR 0
#define IER 1
#define FCR 2
#define LCR 3
#define LSR 5

#define LSR_TX_IDLE (1 << 5)
#define LSR_RX_READY (1 << 0)

#define LINE_MAX 128

static struct dev_info info;
static char line[LINE_MAX];
static int linelen;

// The 16550 FIFO holds only 16 bytes.  While the service is writing
// output it must keep draining RX into this queue, or a command typed
// in one burst loses characters and adjacent commands merge.
#define RXQ_SIZE 256
static char rxq[RXQ_SIZE];
static int rxr, rxw;

#define R(r) (*(volatile unsigned char*)(info.mmio_va + info.mmio_off + (r)))

static void
logmsg(const char *s)
{
  int n = 0;
  while(s[n])
    n++;
  svc_log(s, n);
}

static void
fail(const char *s)
{
  logmsg(s);
  exit(1);
}

static int
getc(void)
{
  if(R(LSR) & LSR_RX_READY)
    return R(RHR);
  return -1;
}

static void
poll_rx(void)
{
  int c;
  while((c = getc()) >= 0){
    if(rxw - rxr < RXQ_SIZE)
      rxq[rxw++ % RXQ_SIZE] = (char)c;
  }
}

static void
putc(int c)
{
  while(!(R(LSR) & LSR_TX_IDLE))
    poll_rx();
  R(THR) = c;
  poll_rx();
}

static void
echo_backspace(void)
{
  putc('\b');
  putc(' ');
  putc('\b');
}

static void
submit(void)
{
  if(linelen > 0)
    console_input(line, linelen);
  linelen = 0;
}

static void
input(int c)
{
  if(c == 0)
    return;

  switch(c){
  case 0x10: // ^P: process list stays in the kernel
    console_ctrl(c);
    return;
  case 0x15: { // ^U: kill line
    while(linelen > 0 && line[linelen-1] != '\n'){
      linelen--;
      echo_backspace();
    }
    return;
  }
  case 0x08: // backspace
  case 0x7f:
    if(linelen > 0){
      linelen--;
      echo_backspace();
    }
    return;
  }

  c = (c == '\r') ? '\n' : c;
  putc(c);
  line[linelen++] = c;
  if(c == '\n' || c == 4 || linelen == LINE_MAX)
    submit();
}

// Process queued RX; echo inside input() polls RX again, so repeat
// until both the queue and the hardware FIFO are empty.
static void
service_input(void)
{
  for(;;){
    poll_rx();
    if(rxr == rxw)
      return;
    while(rxr != rxw){
      int c = (unsigned char)rxq[rxr++ % RXQ_SIZE];
      input(c);
    }
  }
}

static void
drain_output(void)
{
  char c;

  // Consume one byte at a time: if this generation dies mid-write, the
  // bytes not yet taken from the kernel ring stay there for the next
  // generation instead of being lost with a local buffer.
  while(console_readlog(&c, 1) == 1)
    putc((unsigned char)c);
}

static void
init_uart(void)
{
  R(IER) = 0;
  R(LCR) = 0x80;   // baud latch
  R(0) = 0x03;     // 38.4K LSB
  R(1) = 0x00;     // 38.4K MSB
  R(LCR) = 0x03;   // 8 bits, no parity
  R(FCR) = 0x07;   // enable and clear FIFOs
  R(IER) = 0x01;   // receive interrupts only; TX is polled
}

int
main(void)
{
  if(dev_map(DEV_CONSOLE, &info) < 0)
    fail("svcconsole: dev_map\n");
  init_uart();
  logmsg("svcconsole: mapped\n");

  // console_readlog and console_input only accept the READY generation.
  // Draining RX earlier would echo a line that the kernel then rejects.
  if(svc_ready() < 0)
    fail("svcconsole: ready\n");
  logmsg("svcconsole: ready\n");
  drain_output();
  service_input();

  for(;;){
    uint64 ev = dev_wait(DEV_CONSOLE);
    if((long)ev < 0)
      exit(1);
    if(ev & DEV_EV_KLOG)
      drain_output();
    if(ev & DEV_EV_IRQ)
      service_input();
    if(dev_ack(DEV_CONSOLE, ev) < 0)
      exit(1);
    // Kernel output and input can arrive between the drain and the ack;
    // the ack clears the event, so check both once more.
    drain_output();
    service_input();
  }
}

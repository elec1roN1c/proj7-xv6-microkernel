// Based on MIT xv6 rev5 via BUAA HandsoMeOS 41290d3. See src/NOTICE.md.
#include "kernel/types.h"
#include "kernel/stat.h"
#include "user/user.h"

#include <stdarg.h>

static char digits[] = "0123456789ABCDEF";

// Keep buffering local to one call so prompts need no newline.
struct output {
  int fd;
  int n;
  char buf[64];
};

static void
flush(struct output *out)
{
  int off = 0;
  while(off < out->n){
    int n = write(out->fd, out->buf + off, out->n - off);
    if(n <= 0){
      out->n = -1;  // Stop this call on error or lack of progress.
      return;
    }
    off += n;
  }
  out->n = 0;
}

static void
putc(struct output *out, char c)
{
  if(out->n < 0)
    return;
  out->buf[out->n++] = c;
  if(out->n == sizeof(out->buf))
    flush(out);
}

static void
printint(struct output *out, long long xx, int base, int sgn)
{
  char buf[20];
  int i, neg;
  uint64 x;

  neg = 0;
  if(sgn && xx < 0){
    neg = 1;
    x = -(uint64)xx;
  } else {
    x = xx;
  }

  i = 0;
  do{
    buf[i++] = digits[x % base];
  }while((x /= base) != 0);
  if(neg)
    buf[i++] = '-';

  while(--i >= 0)
    putc(out, buf[i]);
}

static void
printptr(struct output *out, uint64 x) {
  int i;
  putc(out, '0');
  putc(out, 'x');
  for (i = 0; i < (sizeof(uint64) * 2); i++, x <<= 4)
    putc(out, digits[x >> (sizeof(uint64) * 8 - 4)]);
}

// Print to the given fd. Only understands %d, %x, %p, %c, %s.
void
vprintf(int fd, const char *fmt, va_list ap)
{
  struct output out = { .fd = fd };
  char *s;
  int c0, c1, c2, i, state;

  state = 0;
  for(i = 0; fmt[i]; i++){
    c0 = fmt[i] & 0xff;
    if(state == 0){
      if(c0 == '%'){
        state = '%';
      } else {
        putc(&out, c0);
      }
    } else if(state == '%'){
      c1 = c2 = 0;
      if(c0) c1 = fmt[i+1] & 0xff;
      if(c1) c2 = fmt[i+2] & 0xff;
      if(c0 == 'd'){
        printint(&out, va_arg(ap, int), 10, 1);
      } else if(c0 == 'l' && c1 == 'd'){
        printint(&out, va_arg(ap, uint64), 10, 1);
        i += 1;
      } else if(c0 == 'l' && c1 == 'l' && c2 == 'd'){
        printint(&out, va_arg(ap, uint64), 10, 1);
        i += 2;
      } else if(c0 == 'u'){
        printint(&out, va_arg(ap, uint32), 10, 0);
      } else if(c0 == 'l' && c1 == 'u'){
        printint(&out, va_arg(ap, uint64), 10, 0);
        i += 1;
      } else if(c0 == 'l' && c1 == 'l' && c2 == 'u'){
        printint(&out, va_arg(ap, uint64), 10, 0);
        i += 2;
      } else if(c0 == 'x'){
        printint(&out, va_arg(ap, uint32), 16, 0);
      } else if(c0 == 'l' && c1 == 'x'){
        printint(&out, va_arg(ap, uint64), 16, 0);
        i += 1;
      } else if(c0 == 'l' && c1 == 'l' && c2 == 'x'){
        printint(&out, va_arg(ap, uint64), 16, 0);
        i += 2;
      } else if(c0 == 'p'){
        printptr(&out, va_arg(ap, uint64));
      } else if(c0 == 'c'){
        putc(&out, va_arg(ap, uint32));
      } else if(c0 == 's'){
        if((s = va_arg(ap, char*)) == 0)
          s = "(null)";
        for(; *s; s++)
          putc(&out, *s);
      } else if(c0 == '%'){
        putc(&out, '%');
      } else {
        // Unknown % sequence.  Print it to draw attention.
        putc(&out, '%');
        putc(&out, c0);
      }

      state = 0;
    }
  }
  flush(&out);
}

void
fprintf(int fd, const char *fmt, ...)
{
  va_list ap;

  va_start(ap, fmt);
  vprintf(fd, fmt, ap);
}

void
printf(const char *fmt, ...)
{
  va_list ap;

  va_start(ap, fmt);
  vprintf(1, fmt, ap);
}

// Host test: link the real formatter to a deterministic short writer.
#define write test_write
#include "user/printf.c"

static char bytes[128];
static int count, calls, limit = 32, fail_at, error, expected_fd = 1;

int
write(int fd, const void *src, int n)
{
  if(fd != expected_fd || n < 1 || n > 32 || count + n > sizeof(bytes))
    __builtin_trap();
  if(++calls == fail_at)
    return error;
  if(n > limit)
    n = limit;
  for(int i = 0; i < n; i++)
    bytes[count++] = ((const char *)src)[i];
  return n;
}

static int
matches(const char *s, int len)
{
  if(count != len)
    return 0;
  for(int i = 0; i < len; i++)
    if(s[i] != bytes[i])
      return 0;
  return 1;
}

int
main(void)
{
  char s[98];
  for(int n = 0; n < sizeof(s); n++){
    if(n)
      s[n-1] = 'a' + n % 26;
    s[n] = 0;
    count = calls = 0;
    printf("%s", s);
    if(!matches(s, n) || calls != (n+31)/32)
      return 1;
  }

  expected_fd = 7;
  limit = 3;
  count = calls = 0;
  fprintf(7, "%s", s);
  if(!matches(s, 97) || calls != 34)
    return 2;
  for(error = -1; error <= 0; error++){
    fail_at = 2;
    count = calls = 0;
    fprintf(7, "%s", s);
    if(!matches(s, 3) || calls != 2)
      return 3;
  }

  expected_fd = 1;
  count = calls = fail_at = 0;
  const char want[] = "-17/42/FA/0x0000000000000123/\0/%/ok";
  printf("%d/%u/%x/%p/%c/%%/%s", -17, 42u, 250u, (void*)0x123, 0, "ok");
  if(!matches(want, sizeof(want)-1))
    return 4;
  return 0;
}

// SPDX-License-Identifier: BSD-2-Clause
// Small shell client. Other programs use fs_ticket() with binary payloads.
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/ticket.h"
#include "user/user.h"

static void
fail(char *what)
{
  fprintf(2, "receipt: %s\n", what);
  exit(1);
}

static uint64
number(char *s, uint64 max)
{
  uint64 n = 0;
  if(!*s)
    fail("missing number");
  for(; *s; s++){
    uint digit = *s - '0';
    if(digit > 9 || n > (max - digit) / 10)
      fail("invalid number");
    n = n * 10 + digit;
  }
  return n;
}

static void
show(struct fs_ticket *t)
{
  char *state = t->state == RECEIPT_PREPARED ? "prepared" :
                t->state == RECEIPT_COMMITTED ? "committed" : "acked";
  printf("slot %u id %lu client %u ino %u off %u count %u %s result %d\n",
         t->slot, t->id, t->client, t->inum, t->offset, t->count, state, t->result);
}

int
main(int argc, char **argv)
{
  int list = argc == 3 && !strcmp(argv[1], "list");
  int prepare = argc == 6 && !strcmp(argv[1], "prepare");
  int submit = argc == 5 && !strcmp(argv[1], "submit");
  int ack = argc == 4 && !strcmp(argv[1], "ack");
  int cancel = argc == 4 && !strcmp(argv[1], "cancel");
  if(!list && !prepare && !submit && !ack && !cancel)
    fail("list file | prepare file client offset count | submit file id text | ack file id | cancel file id");
  int fd = open(argv[2], O_RDWR);
  if(fd < 0)
    fail("open failed");
  if(prepare){
    struct fs_ticket t = { .client = number(argv[3], ~0U),
                           .offset = number(argv[4], ~0U), .count = number(argv[5], ~0U) };
    if(fs_ticket(fd, TICKET_PREPARE, &t, 0))
      fail("cannot reserve, check list");
    show(&t);
    exit(0);
  }

  uint64 id = list ? 0 : number(argv[3], ~0UL);
  int found = 0;
  for(int i = 0; i < 2; i++){
    struct fs_ticket t = { .slot = i };
    int rc = fs_ticket(fd, TICKET_FIND, &t, 0);
    if(rc == -1)
      continue;
    if(rc)
      fail("status unavailable");
    if(list){
      show(&t);
      found++;
      continue;
    }
    if(t.id != id)
      continue;
    if(cancel){
      if(fs_ticket(fd, TICKET_CANCEL, &t, 0))
        fail("not cancelled");
      printf("cancelled %lu\n", id);
      exit(0);
    }
    if(submit && strlen(argv[4]) != t.count)
      fail("wrong length");
    rc = fs_ticket(fd, submit ? TICKET_SUBMIT : TICKET_ACK, &t, submit ? argv[4] : 0);
    if(rc != (int)t.count)
      fail("check list before retry");
    printf("%s %lu result %d\n", submit ? "submitted" : "acked", id, rc);
    exit(0);
  }
  if(!list)
    fail("no matching id");
  if(!found)
    printf("no receipts\n");
  exit(0);
}

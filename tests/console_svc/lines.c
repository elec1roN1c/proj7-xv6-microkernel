// SPDX-License-Identifier: BSD-2-Clause
// A pipe starts the writers together. Each message exceeds the former
// 32-byte printf buffer, like the completion line of the SMP bigfile job.
#include "kernel/types.h"
#include "user/user.h"

int
main(void)
{
  int gate[2], status;
  char byte;
  if(pipe(gate) < 0)
    exit(1);
  for(int id = 0; id < 6; id++){
    int pid = fork();
    if(pid < 0)
      exit(1);
    if(pid == 0){
      close(gate[1]);
      if(read(gate[0], &byte, 1) != 0)
        exit(1);
      for(int seq = 0; seq < 24; seq++)
        printf("line %d %d 0123456789abcdef0123456789abcdef end %d\n", id, seq, id);
      exit(0);
    }
  }
  close(gate[1]);
  for(int i = 0; i < 6; i++)
    if(wait(&status) < 0 || status != 0)
      exit(1);
  printf("lines done\n");
  exit(0);
}

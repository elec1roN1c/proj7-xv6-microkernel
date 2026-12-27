// Link against kernel/string.c compiled with -Dmemmove=kernel_move.
#include <stdio.h>
#include <string.h>

extern void *kernel_move(void *, const void *, unsigned int);

int
main(void)
{
  static const unsigned sizes[] = {0, 1, 2, 4, 7, 8, 9, 15, 16, 17, 31, 32, 63, 64,
                                   127, 128, 511, 512, 513, 1023, 1024, 1025, 2048, 4096};
  _Alignas(8) unsigned char data[8320], expected[8320];
  unsigned cases = 0;
  for(unsigned i = 0; i < sizeof(sizes)/sizeof(sizes[0]); i++){
    unsigned n = sizes[i];
    for(unsigned from = 0; from < 16; from++){
      for(unsigned to = 0; to < 16; to++){
        for(unsigned gap = 0; gap <= 4096; gap += 4096){
          for(unsigned j = 0; j < sizeof(data); j++)
            data[j] = expected[j] = (j*113 + j/17) & 255;
          memmove(expected + gap + to, expected + from, n);
          void *dst = data + gap + to;
          if(kernel_move(dst, data + from, n) != dst || memcmp(data, expected, sizeof(data))){
            printf("move failed: src=%u dst=%u n=%u\n", from, gap+to, n);
            return 1;
          }
          cases++;
        }
      }
    }
  }
  printf("kernel memmove: %u cases PASS\n", cases);
  return 0;
}

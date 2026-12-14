// Long-term locks for processes
struct sleeplock {
  uint locked;       // Is the lock held?
  uint waiters;      // Sleepers and woken contenders still reacquiring lk.
  struct spinlock lk; // spinlock protecting this sleep lock
  
  // For debugging:
  char *name;        // Name of lock.
  int pid;           // Process holding lock
};


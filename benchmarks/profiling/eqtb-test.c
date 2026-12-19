/* GNU ld fault injection for XeTeX's Linux Unicode table loader.  */
#define _GNU_SOURCE
#define EXTERN extern
#include "xetexd.h"
#include <assert.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <unistd.h>
#include <stdarg.h>

memoryword *zeqtb;
enum failure { normal, disabled, reserve, backing, short_write, replace, repair, capped };
static enum failure mode;
static int mappings, writes, creates;

extern void *__real_mmap (void *, size_t, int, int, int, off_t);
extern ssize_t __real_write (int, const void *, size_t);
extern long __real_syscall (long, ...);
void *__wrap_mmap (void *, size_t, int, int, int, off_t);
ssize_t __wrap_write (int, const void *, size_t);
long __wrap_syscall (long, ...);

void *
__wrap_mmap (void *addr, size_t size, int prot, int flags, int fd, off_t off)
{
  if (flags & MAP_FIXED) {
    ++mappings;
    if (mode == repair && (flags & MAP_ANONYMOUS))
      return MAP_FAILED;
    if ((mode == replace || mode == repair) && mappings == 2) {
      /* The failed replacement may already have unmapped the target.  */
      assert (!munmap (addr, size));
      return MAP_FAILED;
    }
  } else if (mode == reserve)
    return MAP_FAILED;
  return __real_mmap (addr, size, prot, flags, fd, off);
}

ssize_t
__wrap_write (int fd, const void *data, size_t size)
{
  ++writes;
  if (mode == short_write)
    size--;
  return __real_write (fd, data, size);
}

long
__wrap_syscall (long number, ...)
{
  va_list args;
  const char *name;
  unsigned int flags;
  assert (number == SYS_memfd_create);
  ++creates;
  if (mode == backing)
    return -1;
  va_start (args, number);
  name = va_arg (args, const char *);
  flags = va_arg (args, unsigned int);
  va_end (args);
  return __real_syscall (number, name, flags);
}

int
main (void)
{
  const size_t first_index = 1733, length = 4 * 32768 + 19;
  size_t i, total = first_index + length + 9217;
  memoryword before, repeated, after;
  memset (&before, 0x25, sizeof (before));
  memset (&repeated, 0x8b, sizeof (repeated));
  memset (&after, 0x57, sizeof (after));

  for (mode = normal; mode <= capped; ++mode) {
    mappings = writes = creates = 0;
    if (mode == capped) {
      struct rlimit no_files = { 0, 0 };
      assert (!setrlimit (RLIMIT_FSIZE, &no_files));
    }
    assert (!setenv ("BANGTEX_EQTB_COW", mode == disabled ? "0" : "1", 1));
    zeqtb = bangtex_eqtb_new (total);
    for (i = 0; i < first_index - 1; ++i)
      zeqtb[i] = before;
    zeqtb[i] = repeated;
    for (i = first_index + length; i < total; ++i)
      zeqtb[i] = after;
    bangtex_eqtb_repeat (first_index, length);
    for (i = 0; i < total; ++i) {
      memoryword *expected = i < first_index - 1 ? &before
                             : i < first_index + length ? &repeated : &after;
      assert (!memcmp (&zeqtb[i], expected, sizeof (*expected)));
    }
    zeqtb[first_index + 40000] = after;
    assert (!memcmp (zeqtb + first_index + 40000 - 32768, &repeated, sizeof (after)));
    assert (!memcmp (zeqtb + first_index + 40000 + 32768, &repeated, sizeof (after)));
    if (mode == normal)
      assert (mappings >= 3);
    if (mode == reserve || mode == disabled || mode == capped)
      assert (!creates);
    if (mode == backing)
      assert (creates == 1 && !writes);
    if (mode == short_write)
      assert (writes == 1 && !mappings);
    if (mode == replace || mode == repair)
      assert (mappings == 3);
    bangtex_eqtb_free (zeqtb);
  }
  return 0;
}

/* Restore repeated values in XeTeX's Unicode tables.  A format stores
   large constant ranges as one word followed by a repeat count.  */
#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE
#endif
#define EXTERN extern
#include "xetexd.h"

#ifdef __linux__
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <unistd.h>
#if defined(SYS_memfd_create) && defined(MAP_ANONYMOUS) && defined(MFD_CLOEXEC)
#define BT_EQTB_COW 1
#endif
#endif

#ifdef BT_EQTB_COW
/* Only the main interpreter loads formats.  The reservation belongs
   exclusively to zeqtb, never to the heap or to an adjacent allocation.  */
#define TEMPLATE_WORDS 32768
static size_t mapped_words, page_words;
#endif

memoryword *
bangtex_eqtb_new (size_t words)
{
#ifdef BT_EQTB_COW
  const char *setting = getenv ("BANGTEX_EQTB_COW");
  long page = sysconf (_SC_PAGESIZE);
  struct rlimit file_limit;
  /* Even a write to an anonymous file can raise SIGXFSZ.  */
  if ((!setting || !STREQ (setting, "0")) && page > 0
      && page % sizeof (memoryword) == 0
      && (TEMPLATE_WORDS * sizeof (memoryword)) % page == 0
      && getrlimit (RLIMIT_FSIZE, &file_limit) == 0
      && file_limit.rlim_cur >= TEMPLATE_WORDS * sizeof (memoryword)) {
    void *p = mmap (NULL, words * sizeof (memoryword), PROT_READ | PROT_WRITE,
                    MAP_ANONYMOUS | MAP_PRIVATE, -1, 0);
    if (p != MAP_FAILED) {
      mapped_words = words;
      page_words = page / sizeof (memoryword);
      return p;
    }
  }
#endif
  return xmalloc (words * sizeof (memoryword));
}

void
bangtex_eqtb_free (memoryword *p)
{
#ifdef BT_EQTB_COW
  if (mapped_words) {
    munmap (p, mapped_words * sizeof (*p));
    mapped_words = 0;
    return;
  }
#endif
  free (p);
}

#ifdef BT_EQTB_COW
/* Prepare the backing store before replacing any pages.  In particular,
   a short write must not leave the interpreter with a truncated mapping.  */
static int
eqtb_template (memoryword value, size_t words)
{
  size_t i, bytes = words * sizeof (memoryword);
  memoryword *data;
  int fd = syscall (SYS_memfd_create, "bangtex-eqtb", MFD_CLOEXEC);
  if (fd < 0)
    return -1;
  data = malloc (bytes);
  if (!data) {
    close (fd);
    return -1;
  }
  for (i = 0; i < words; ++i)
    data[i] = value;
  if (write (fd, data, bytes) != (ssize_t) bytes) {
    close (fd);
    fd = -1;
  }
  free (data);
  return fd;
}
#endif

void
bangtex_eqtb_repeat (size_t from, size_t count)
{
  size_t i = from, limit = from + count;
  memoryword value = zeqtb[from - 1];
#ifdef BT_EQTB_COW
  if (mapped_words && limit <= mapped_words) {
    size_t start = ((from + page_words - 1) / page_words) * page_words;
    size_t end = (limit / page_words) * page_words;
    if (start < end) {
      size_t words = end - start < TEMPLATE_WORDS ? end - start : TEMPLATE_WORDS;
      int fd = eqtb_template (value, words);
      if (fd >= 0) {
        for (; i < start; ++i)
          zeqtb[i] = value;
        while (i < end) {
          size_t part = end - i < words ? end - i : words;
          /* Only replace complete pages inside the reserved range.
             MAP_PRIVATE makes writes to different aliases independent.  */
          if (mmap (zeqtb + i, part * sizeof (value), PROT_READ | PROT_WRITE,
                    MAP_FIXED | MAP_PRIVATE, fd, 0) == MAP_FAILED) {
            memoryword *copy;
            /* A failed replacement need not preserve the target pages.
               Repair just that part to avoid duplicating the entire table
               under address-space pressure.  */
            if (mmap (zeqtb + i, part * sizeof (value), PROT_READ | PROT_WRITE,
                      MAP_FIXED | MAP_PRIVATE | MAP_ANONYMOUS, -1, 0) != MAP_FAILED)
              break;
            /* If fixed mappings are unavailable, copy only the unaffected
               prefix and suffix, including the extended hash region.  */
            copy = xmalloc (mapped_words * sizeof (value));
            memcpy (copy, zeqtb, from * sizeof (value));
            memcpy (copy + limit, zeqtb + limit,
                    (mapped_words - limit) * sizeof (value));
            bangtex_eqtb_free (zeqtb);
            zeqtb = copy;
            i = from;
            break;
          }
          i += part;
        }
        close (fd);
      }
    }
  }
#endif
  for (; i < limit; ++i)
    zeqtb[i] = value;
}

/* Linux/glibc diagnostic, solely for the single-threaded layout comparison.
   Count requested bytes, not live or peak heap size. */
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

extern void *__libc_malloc(size_t);
extern void *__libc_calloc(size_t, size_t);
extern void *__libc_realloc(void *, size_t);
extern void __libc_free(void *);
static unsigned long long allocations, zeroed, resized, released, bytes;

void *
malloc(size_t n)
{
    allocations++;
    bytes += n;
    return __libc_malloc(n);
}

void *
calloc(size_t n, size_t size)
{
    zeroed++;
    bytes += n * size;
    return __libc_calloc(n, size);
}

void *
realloc(void *p, size_t n)
{
    resized++;
    bytes += n;
    return __libc_realloc(p, n);
}

void
free(void *p)
{
    released++;
    __libc_free(p);
}

static void __attribute__((destructor))
report(void)
{
    if (getenv("BT_COUNT_ALLOC"))
        dprintf(STDERR_FILENO, "BT-ALLOC %llu %llu %llu %llu %llu\n",
                allocations, zeroed, resized, released, bytes);
}

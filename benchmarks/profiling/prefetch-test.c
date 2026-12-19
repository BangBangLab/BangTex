/* Standalone differential and cancellation tests. Run under a timeout. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "format-prefetch.h"
#include "bangtex-format.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <semaphore.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <zlib.h>

#define MIB BANGTEX_FORMAT_BUFFER_SIZE
static int fail_create, fail_allocate, attempts;
static int fail_fd = -1;
static pthread_t caller;
static sem_t full;
static unsigned char data[20 * MIB + 73];
static unsigned char actual[sizeof data];

extern __typeof__(pthread_create) __real_pthread_create, __wrap_pthread_create;
extern __typeof__(pthread_cond_wait) __real_pthread_cond_wait, __wrap_pthread_cond_wait;
extern __typeof__(read) __real_read, __wrap_read;
extern __typeof__(calloc) __real_calloc, __wrap_calloc;

int
__wrap_pthread_create(pthread_t *thread, const pthread_attr_t *attr,
                      void *(*start)(void *), void *arg)
{
    attempts++;
    if (fail_create)
        return EAGAIN;
    return __real_pthread_create(thread, attr, start, arg);
}

void *
__wrap_calloc(size_t n, size_t size)
{
    return fail_allocate ? NULL : __real_calloc(n, size);
}

ssize_t
__wrap_read(int fd, void *buf, size_t count)
{
    if (fd == fail_fd) {
        errno = EIO;
        return -1;
    }
    return __real_read(fd, buf, count);
}

int
__wrap_pthread_cond_wait(pthread_cond_t *cond, pthread_mutex_t *mutex)
{
    /* Only the producer waits on the full queue. No timing assumptions. */
    if (!pthread_equal(caller, pthread_self()))
        assert(sem_post(&full) == 0);
    return __real_pthread_cond_wait(cond, mutex);
}

static void
write_member(const char *path, unsigned start, unsigned count)
{
    gzFile file = gzopen(path, start ? "ab" : "wb");
    assert(file);
    assert(gzsetparams(file, BANGTEX_FORMAT_GZIP_LEVEL, Z_DEFAULT_STRATEGY) == Z_OK);
    assert(gzwrite(file, data + start, count) == (int)count);
    assert(gzclose(file) == Z_OK);
}

static void
compare(const char *path, int large)
{
    static const unsigned sizes[] = {1, 0, 4, MIB - 5, 2 * MIB, MIB + 19, 7, 10 * MIB};
    int fd = open(path, O_RDONLY);
    bt_prefetch *q = bt_prefetch_start(fd, 0);
    gzFile ref = gzopen(path, "rb");
    unsigned pos = 0, i = 0;
    int ok, got, closed;
    unsigned char *expected = malloc(sizeof data);
    assert(q && ref && expected && gzbuffer(ref, MIB) == 0);
    assert(!bt_prefetch_read(q, NULL, 1));
    assert(!bt_prefetch_read(q, actual, -1));
    assert(bt_prefetch_read(q, NULL, 0));
    do {
        unsigned n = large ? sizeof data : sizes[i++ % (sizeof sizes / sizeof *sizes)];
        if (n > sizeof data - pos)
            n = sizeof data - pos;
        got = gzread(ref, expected, n);
        ok = bt_prefetch_read(q, actual, (int)n);
        assert(ok == (got == (int)n));
        if (!ok)
            break;
        assert(!memcmp(actual, expected, n));
        pos += n;
    } while (pos < sizeof data);
    if (pos == sizeof data) {
        assert(!bt_prefetch_read(q, actual, 1));
        assert(gzread(ref, expected, 1) <= 0);
    }
    closed = gzclose(ref);
    assert(bt_prefetch_finish(q) == (closed == Z_OK));
    assert(close(fd) == 0);
    free(expected);
}

/* Exercise the real owner, including a failed start before consuming any
   bytes and repeated cleanup after abandoning a partially read stream. */
static void
check_owner(const char *path, const char *option, int expected)
{
    bangtexformat stream;
    int prior = attempts;
    if (option)
        assert(!setenv("BANGTEX_FMT_PREFETCH", option, 1));
    else
        assert(!unsetenv("BANGTEX_FMT_PREFETCH"));
    stream = bangtex_format_open(fopen(path, "rb"), BANGTEX_FMT_READ);
    assert(stream && attempts == prior + expected);
    assert(bangtex_format_read(stream, actual, 3 * MIB));
    assert(!memcmp(actual, data, 3 * MIB));
    assert(bangtex_format_close(&stream));
    assert(!stream && bangtex_format_close(&stream));
}

/* Exercise speculation separately from opening the selected file. A worker
   attempt before open and none at open means the early queue was adopted. */
static void
check_hint(const char *path, int multicore)
{
    char *absolute = realpath(path, NULL);
    int prior = attempts;
    bangtexformat stream;
    FILE *fp;
    struct timespec times[2] = {{1, 0}, {1, 0}};

    assert(absolute && !unsetenv("BANGTEX_FMT_PREFETCH"));
    bangtex_format_hint(path);
    assert(attempts == prior);
    bangtex_format_hint(absolute);
    assert(attempts == prior + multicore);
    check_owner(path, NULL, 0);
    if (!multicore) {
        free(absolute);
        return;
    }
    prior = attempts;
    assert(!setenv("BANGTEX_FMT_PREFETCH", "0", 1));
    bangtex_format_hint(absolute);
    assert(attempts == prior);
    assert(!unsetenv("BANGTEX_FMT_PREFETCH"));
    fail_allocate = 1;
    bangtex_format_hint(absolute);
    fail_allocate = 0;
    assert(attempts == prior);
    fail_create = 1;
    bangtex_format_hint(absolute);
    fail_create = 0;
    assert(attempts == prior + 1);
    check_owner(path, NULL, 1);

    bangtex_format_hint(absolute);
    assert(!bangtex_format_open(NULL, BANGTEX_FMT_READ));
    check_owner(path, NULL, 1);
    bangtex_format_hint(absolute);
    check_owner(path, "0", 0);
    assert(!unsetenv("BANGTEX_FMT_PREFETCH"));

    /* Same inode and size, new metadata. */
    bangtex_format_hint(absolute);
    assert(!utimensat(AT_FDCWD, path, times, 0));
    check_owner(path, NULL, 1);
    /* Same pathname and size, different inode with different contents. */
    bangtex_format_hint(absolute);
    fp = fopen("replacement", "wb");
    assert(fp && !ftruncate(fileno(fp), 2 * MIB));
    assert(fwrite("changed", 1, 7, fp) == 7 && !fclose(fp));
    assert(!rename(path, "original") && !rename("replacement", path));
    stream = bangtex_format_open(fopen(path, "rb"), BANGTEX_FMT_READ);
    assert(stream && bangtex_format_read(stream, actual, 7));
    assert(!memcmp(actual, "changed", 7) && bangtex_format_close(&stream));
    assert(!unlink(path) && !symlink("original", path));
    prior = attempts;
    bangtex_format_hint(absolute);
    assert(!unlink(path) && !mkfifo(path, 0600));
    bangtex_format_hint(absolute);
    assert(attempts == prior);
    assert(!unlink(path) && !rename("original", path));
    free(absolute);
}

int
main(void)
{
    char path[] = "prefetch-XXXXXX.fmt";
    unsigned i;
    int fd = mkstemps(path, 4);
    int pipefd[2];
    bt_prefetch *q;
    off_t end;
    assert(fd >= 0);
    caller = pthread_self();
    assert(sem_init(&full, 0, 0) == 0);
    for (i = 0; i < sizeof data; i++)
        data[i] = (unsigned char)((i * 19 + (i >> 10)) ^ (i >> 15));
    assert(write(fd, "plain", 5) == 5);
    assert(lseek(fd, 0, SEEK_SET) == 0);
    assert(!bt_prefetch_start(fd, 0) && lseek(fd, 0, SEEK_CUR) == 0);
    assert(pipe(pipefd) == 0);
    assert(!bt_prefetch_start(pipefd[0], 0));
    close(pipefd[0]);
    close(pipefd[1]);
    write_member(path, 0, sizeof data);
    /* The patterned member compresses below the automatic threshold.
       Padding after the gzip member changes only the file size.  */
    end = lseek(fd, 0, SEEK_END);
    assert(end > 0 && end < 2 * MIB && !lseek(fd, 0, SEEK_SET));
    check_owner(path, NULL, 0);
    assert(!ftruncate(fd, 2 * MIB));
#ifdef CPU_COUNT
    {
        cpu_set_t allowed, one;
        if (sched_getaffinity(0, sizeof allowed, &allowed) == 0) {
            check_hint(path, CPU_COUNT(&allowed) > 1);
            check_owner(path, NULL, CPU_COUNT(&allowed) > 1);
            CPU_ZERO(&one);
            for (i = 0; i < CPU_SETSIZE; ++i)
                if (CPU_ISSET(i, &allowed)) {
                    CPU_SET(i, &one);
                    break;
                }
            if (sched_setaffinity(0, sizeof one, &one) == 0) {
                check_hint(path, 0);
                check_owner(path, NULL, 0);
                check_owner(path, "1", 1);
                assert(!sched_setaffinity(0, sizeof allowed, &allowed));
            }
        }
    }
#endif
    assert(!ftruncate(fd, end));
    fail_allocate = 1;
    assert(!bt_prefetch_start(fd, 0) && lseek(fd, 0, SEEK_CUR) == 0);
    check_owner(path, "1", 0);
    fail_allocate = 0;
    check_owner(path, "0", 0);
    check_owner(path, "yes", 0);
    check_owner(path, "1", 1);
    fail_create = 1;
    assert(!bt_prefetch_start(fd, 0) && lseek(fd, 0, SEEK_CUR) == 0);
    check_owner(path, "1", 1);
    fail_create = 0;
    fail_fd = fd;
    q = bt_prefetch_start(fd, 0);
    assert(q && !bt_prefetch_read(q, actual, 1) && bt_prefetch_finish(q));
    fail_fd = -1;
    for (i = 0; i < 32; i++) {
        /* Discard any notification from an earlier, already joined run. */
        while (!sem_trywait(&full))
            ;
        assert(errno == EAGAIN);
        assert(lseek(fd, 0, SEEK_SET) == 0);
        q = bt_prefetch_start(fd, 0);
        assert(q);
        if (i % 2)
            assert(sem_wait(&full) == 0);
        assert(bt_prefetch_finish(q));
    }
    compare(path, 0);
    compare(path, 1);
    write_member(path, 0, MIB + 17);
    write_member(path, MIB + 17, 0);
    write_member(path, MIB + 17, sizeof data - MIB - 17);
    compare(path, 0);
    compare(path, 1);
    end = lseek(fd, 0, SEEK_END);
    assert(end > 10 && !ftruncate(fd, end - 5));
    compare(path, 0);
    compare(path, 1);
    for (i = 1; i <= 5; i++) {
        unsigned char c;
        write_member(path, 0, i * MIB);
        end = lseek(fd, 0, SEEK_END);
        assert(pread(fd, &c, 1, end - 8) == 1);
        c ^= 1;
        assert(pwrite(fd, &c, 1, end - 8) == 1);
        compare(path, 0);
        compare(path, 1);
    }
    assert(!sem_destroy(&full));
    assert(!close(fd));
    assert(!unlink(path));
    puts("prefetch checks passed");
    return 0;
}

/* Single-producer gzip transport. No TeX state or callbacks. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "bangtex-format.h"
#include "format-prefetch.h"
#include <pthread.h>
#include <sched.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <zlib.h>

#define BLOCK BANGTEX_FORMAT_BUFFER_SIZE
#define DEPTH 8
#define REFILL (2 * BLOCK)

#ifdef BT_PREFETCH_STATS
#include <stdio.h>
#include <time.h>
typedef unsigned long long ns;
static ns
now(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t) != 0)
        return 0;
    return (ns)t.tv_sec * 1000000000ULL + t.tv_nsec;
}
#define START_TIMER ns start = now()
#define ADD_TIME(field) q->field += now() - start
#else
#define START_TIMER
#define ADD_TIME(field)
#endif

/* Errors belong to the end of their byte prefix. MEMBER is a successful
   gzip trailer. SHORT denotes a truncated member, reported by gzclose
   even if the caller got all of its requested data. */
enum boundary { MORE, MEMBER, END, SHORT, ERROR };
struct slot {
    unsigned length;
    enum boundary boundary;
    unsigned char data[BLOCK];
};

struct bt_prefetch {
    pthread_t thread;
    pthread_mutex_t mutex;
    pthread_cond_t readable, writable;
    unsigned ready;
    int stop;
    struct slot slots[DEPTH];
    /* Producer only, from pthread_create until pthread_join. */
    int fd;
    z_stream z;
    unsigned char input[BLOCK];
    /* Consumer only. credit counts validated, unconsumed bytes. */
    unsigned head, skip, credit;
    int new_member, truncated;
#ifdef BT_PREFETCH_STATS
    ns startup, waiting, copying, blocked;
    unsigned peak;
#endif
};

static enum boundary
decode(bt_prefetch *q, struct slot *s, int at_header)
{
    z_stream *z = &q->z;
    int result, stop;
    ssize_t n;
    z->next_out = s->data;
    z->avail_out = BLOCK;
    do {
        if (!z->avail_in) {
            pthread_mutex_lock(&q->mutex);
            stop = q->stop;
            pthread_mutex_unlock(&q->mutex);
            if (stop)
                return END;
            n = read(q->fd, q->input, BLOCK);
            if (n < 0)
                return ERROR;
            if (!n)
                return at_header ? END : SHORT;
            z->next_in = q->input;
            z->avail_in = (unsigned)n;
        }
        at_header = 0;
        result = inflate(z, Z_NO_FLUSH);
        if (result == Z_STREAM_END)
            return MEMBER;
        if (result != Z_OK)
            return ERROR;
    } while (z->avail_out);
    return MORE;
}

static void *
produce(void *arg)
{
    bt_prefetch *q = arg;
    unsigned tail = 0;
    int at_header = 1;
    for (;;) {
        struct slot *s = &q->slots[tail];
        enum boundary boundary;
        pthread_mutex_lock(&q->mutex);
        while (q->ready == DEPTH && !q->stop) {
            START_TIMER;
            pthread_cond_wait(&q->writable, &q->mutex);
            ADD_TIME(blocked);
        }
        if (q->stop) {
            pthread_mutex_unlock(&q->mutex);
            return NULL;
        }
        pthread_mutex_unlock(&q->mutex);

        boundary = decode(q, s, at_header);
        s->length = BLOCK - q->z.avail_out;
        s->boundary = boundary;
        pthread_mutex_lock(&q->mutex);
        q->ready++;
#ifdef BT_PREFETCH_STATS
        if (q->peak < q->ready)
            q->peak = q->ready;
#endif
        pthread_cond_signal(&q->readable);
        pthread_mutex_unlock(&q->mutex);
        if (boundary != MORE && boundary != MEMBER)
            return NULL;
        at_header = boundary == MEMBER;
        if (at_header)
            inflateReset(&q->z);
        tail = (tail + 1) % DEPTH;
    }
}

/* Release only after the consumer is done with every byte of the slot.
   Caller holds the mutex. */
static void
advance(bt_prefetch *q)
{
    q->skip = 0;
    q->head = (q->head + 1) % DEPTH;
    q->ready--;
    pthread_cond_signal(&q->writable);
}

/* Match gzread with a 1 MiB gzbuffer. It validates a 2 MiB refill on
   small reads and at a member header, but can inflate a large request
   directly. Reporting errors at ring boundaries would change which WEB
   request fails. Split very large direct reads so at least one full
   refill remains, and never wait for more than five slots at once. */
static int
refill(bt_prefetch *q, unsigned request)
{
    unsigned i = 0, checked = 0, target;
    pthread_mutex_lock(&q->mutex);
    for (;;) {
        const struct slot *s;
        unsigned n;
        while (q->ready <= i) {
            START_TIMER;
            pthread_cond_wait(&q->readable, &q->mutex);
            ADD_TIME(waiting);
        }
        s = &q->slots[(q->head + i) % DEPTH];
        n = s->length - (i ? 0 : q->skip);
        target = q->new_member || request < REFILL || request > 2 * REFILL
                 ? REFILL : request;
        if (checked + n > target) {
            checked = target;
            q->new_member = 0;
            break;
        }
        checked += n;
        if (s->boundary == ERROR)
            goto failed;
        /* gzread stops as soon as the destination fills. If the
           last available byte exactly fills a direct request, the
           missing trailer is outside that request's validation window. */
        if (s->boundary == SHORT && checked < target && (checked || q->new_member))
            q->truncated = 1;
        if (s->boundary == MEMBER && !checked) {
            advance(q);
            q->new_member = 1;
            continue;
        }
        if (s->boundary != MORE || checked == target) {
            q->new_member = s->boundary == MEMBER;
            break;
        }
        i++;
    }
    q->credit = checked;
    pthread_mutex_unlock(&q->mutex);
    return checked != 0;
failed:
    pthread_mutex_unlock(&q->mutex);
    return 0;
}

int
bt_prefetch_read(bt_prefetch *q, void *buffer, int bytes)
{
    unsigned char *out = buffer;
    if (bytes < 0 || (!buffer && bytes))
        return 0;
    while (bytes) {
        const struct slot *s;
        unsigned n;
        if (!q->credit && !refill(q, (unsigned)bytes))
            return 0;
        s = &q->slots[q->head];
        n = s->length - q->skip;
        if (n > q->credit)
            n = q->credit;
        if (n > (unsigned)bytes)
            n = (unsigned)bytes;
        {
            START_TIMER;
            memcpy(out, s->data + q->skip, n);
            ADD_TIME(copying);
        }
        out += n;
        bytes -= n;
        q->skip += n;
        q->credit -= n;
        if (q->skip == s->length) {
            /* A terminal short slot stays visible to a subsequent read. */
            if (s->boundary == SHORT)
                return !bytes;
            pthread_mutex_lock(&q->mutex);
            advance(q);
            pthread_mutex_unlock(&q->mutex);
        }
    }
    return 1;
}

bt_prefetch *
bt_prefetch_start(int fd, int automatic)
{
    struct stat st;
    unsigned char magic[2];
    bt_prefetch *q;
    START_TIMER;
    if (fstat(fd, &st) || !S_ISREG(st.st_mode) || lseek(fd, 0, SEEK_CUR) != 0 ||
        pread(fd, magic, 2, 0) != 2 || magic[0] != 31 || magic[1] != 139)
        return NULL;
    /* Avoid a worker for small inputs or a single allowed CPU.  Explicit
       opt-in still runs the original path, including on one CPU.  */
    if (automatic) {
#if defined(CPU_COUNT)
        cpu_set_t cpus;
        if (st.st_size < REFILL || sched_getaffinity(0, sizeof cpus, &cpus)
            || CPU_COUNT(&cpus) < 2)
            return NULL;
#else
        return NULL;
#endif
    }
    q = calloc(1, sizeof *q);
    if (!q)
        return NULL;
    q->fd = fd;
    q->new_member = 1;
    if (inflateInit2(&q->z, 15 + 16) != Z_OK)
        goto free_queue;
    if (pthread_mutex_init(&q->mutex, NULL))
        goto end_zlib;
    if (pthread_cond_init(&q->readable, NULL))
        goto destroy_mutex;
    if (pthread_cond_init(&q->writable, NULL))
        goto destroy_readable;
    if (pthread_create(&q->thread, NULL, produce, q))
        goto destroy_writable;
    ADD_TIME(startup);
    return q;

destroy_writable:
    pthread_cond_destroy(&q->writable);
destroy_readable:
    pthread_cond_destroy(&q->readable);
destroy_mutex:
    pthread_mutex_destroy(&q->mutex);
end_zlib:
    inflateEnd(&q->z);
free_queue:
    free(q);
    return NULL;
}

int
bt_prefetch_finish(bt_prefetch *q)
{
    int ok = !q->truncated;
    pthread_mutex_lock(&q->mutex);
    q->stop = 1;
    pthread_cond_broadcast(&q->writable);
    pthread_cond_broadcast(&q->readable);
    pthread_mutex_unlock(&q->mutex);
    if (pthread_join(q->thread, NULL))
        abort();  /* Never release memory still owned by a worker. */
#ifdef BT_PREFETCH_STATS
    fprintf(stderr, "BT-PREFETCH %llu %llu %llu %llu %u\n", q->startup,
            q->waiting, q->copying, q->blocked, q->peak);
#endif
    pthread_cond_destroy(&q->writable);
    pthread_cond_destroy(&q->readable);
    pthread_mutex_destroy(&q->mutex);
    inflateEnd(&q->z);
    free(q);
    return ok;
}

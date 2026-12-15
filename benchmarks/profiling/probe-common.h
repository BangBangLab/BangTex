/* Shared monotonic clock and GNU ld --wrap declarations for Linux probes. */
#ifndef BANGTEX_PROBE_COMMON_H
#define BANGTEX_PROBE_COMMON_H

#include <stdlib.h>
#include <time.h>
#include <unistd.h>

typedef unsigned long long bt_ns;

static inline bt_ns
bt_now_ns(clockid_t clock_id)
{
    struct timespec ts;
    if (clock_gettime(clock_id, &ts) != 0)
        abort();
    return (bt_ns)ts.tv_sec * 1000000000ULL + ts.tv_nsec;
}

static inline bt_ns
bt_now_ns_or_exit(clockid_t clock_id, int status)
{
    struct timespec ts;
    if (clock_gettime(clock_id, &ts) != 0)
        _exit(status);
    return (bt_ns)ts.tv_sec * 1000000000ULL + ts.tv_nsec;
}

#define BT_WRAP_DECL(fn) extern __typeof__(fn) __real_##fn, __wrap_##fn

#endif

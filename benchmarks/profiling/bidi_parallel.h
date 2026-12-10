/* Diagnostic only: included in an isolated copy of XeTeX_ext.c. */
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

typedef unsigned long long BidiNs;
struct BidiTotals { BidiNs sum, longest; };
struct BidiNode { struct BidiTotals wall, cpu; unsigned runs; };
static BidiNs bidi_nodes, bidi_runs, bidi_multi, bidi_max_runs, bidi_wall, bidi_cpu;
static BidiNs bidi_saved_wall, bidi_saved_cpu;

static BidiNs bidi_now(clockid_t clock_id)
{
    struct timespec t;
    if (clock_gettime(clock_id, &t)) abort();
    return (BidiNs)t.tv_sec * 1000000000ULL + t.tv_nsec;
}

static void bidi_add(struct BidiTotals *t, BidiNs elapsed)
{
    t->sum += elapsed;
    if (elapsed > t->longest) t->longest = elapsed;
}

static int bidi_timed_layout(struct BidiNode *node, XeTeXLayoutEngine engine,
                             uint16_t *chars, int32_t offset, int32_t count,
                             int32_t max, bool rtl)
{
    BidiNs cpu = bidi_now(CLOCK_THREAD_CPUTIME_ID);
    BidiNs wall = bidi_now(CLOCK_MONOTONIC);
    int result = layoutChars(engine, chars, offset, count, max, rtl);
    wall = bidi_now(CLOCK_MONOTONIC) - wall;
    cpu = bidi_now(CLOCK_THREAD_CPUTIME_ID) - cpu;
    bidi_add(&node->wall, wall);
    bidi_add(&node->cpu, cpu);
    ++node->runs;
    return result;
}

static void bidi_dump(void)
{
    fprintf(stderr, "\nBIDI_BOUND %llu %llu %llu %llu %llu %llu %llu %llu\n",
            bidi_nodes, bidi_runs, bidi_multi, bidi_max_runs, bidi_wall,
            bidi_cpu, bidi_saved_wall, bidi_saved_cpu);
}

static void bidi_end(struct BidiNode *node)
{
    if (!bidi_nodes && atexit(bidi_dump)) abort();
    ++bidi_nodes;
    if (node->runs > 1) ++bidi_multi;
    if (node->runs > bidi_max_runs) bidi_max_runs = node->runs;
    bidi_runs += node->runs;
    bidi_wall += node->wall.sum;
    bidi_cpu += node->cpu.sum;
    bidi_saved_wall += node->wall.sum - node->wall.longest;
    bidi_saved_cpu += node->cpu.sum - node->cpu.longest;
}

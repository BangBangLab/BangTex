/* Linux diagnostic. Count every call, sample scanner intervals separately
   from uninstrumented CPU profiling and acceptance timings. */
#include "token-probe.h"
#include "bangtex-format.h"
#include "probe-common.h"
#include <stdio.h>

static const char *const calls[] = {
    "get_next", "back_input", "expand", "get_x_token", "get_x_token_attempt",
    "macro_call", "file_catcode", "simple_cs", "dont_expand", "caret_rescan", "scantokens"
};
static const char *const branches[] = {
    "file", "control_sequence", "ordinary_char", "parameter", "other_char",
    "end_list", "outer_or_suppressed", "alignment"
};
#define LENGTH(a) (sizeof (a) / sizeof *(a))
/* Last slot measures a complete get_x_token call, including nested work. */
static btstamp counters[LENGTH(calls)];
static btstamp count[LENGTH(branches) + 1], sampled[LENGTH(count)], elapsed[LENGTH(count)];
static btstamp load, reads, bytes, io;
static unsigned state = 20261213;

btstamp
btbegin(void)
{
    state ^= state << 13;
    state ^= state >> 17;
    state ^= state << 5;
    return (state & 1023) == 0 ? bt_now_ns(CLOCK_MONOTONIC) : 0;
}

void
btfinish(btstamp start, int path)
{
    if (start) {
        elapsed[path] += bt_now_ns(CLOCK_MONOTONIC) - start;
        ++sampled[path];
    }
    ++count[path];
}

void
btcount(int id)
{
    if (id == -1)
        load = bt_now_ns(CLOCK_MONOTONIC);
    else if (id == -2)
        load = bt_now_ns(CLOCK_MONOTONIC) - load;
    else
        ++counters[id];
}

BT_WRAP_DECL(bangtex_format_read);
int
__wrap_bangtex_format_read(bangtexformat stream, void *buffer, int size)
{
    btstamp start = bt_now_ns(CLOCK_MONOTONIC);
    int ok = __real_bangtex_format_read(stream, buffer, size);
    io += bt_now_ns(CLOCK_MONOTONIC) - start;
    ++reads;
    if (ok && size > 0)
        bytes += (unsigned)size;
    return ok;
}

static void __attribute__((destructor))
report(void)
{
    unsigned i;
    FILE *out = fopen(".evidence/token-probe.jsonl", "a");
    if (!out)
        return;
    fprintf(out, "{\"load_ns\":%llu,\"read_ns\":%llu,\"read_calls\":%llu,"
            "\"bytes\":%llu,\"calls\":{", load, io, reads, bytes);
    for (i = 0; i < LENGTH(calls); ++i)
        fprintf(out, "%s\"%s\":%llu", i ? "," : "", calls[i], counters[i]);
    fprintf(out, "},\"branches\":{");
    for (i = 0; i < LENGTH(branches); ++i)
        fprintf(out, "%s\"%s\":{\"count\":%llu,\"samples\":%llu,\"ns\":%llu}",
                i ? "," : "", branches[i], count[i], sampled[i], elapsed[i]);
    fprintf(out, "},\"get_x_token\":{\"count\":%llu,\"samples\":%llu,\"ns\":%llu}}\n",
            count[i], sampled[i], elapsed[i]);
    if (fclose(out))
        abort();
}

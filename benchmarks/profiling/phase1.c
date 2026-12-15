/* Linux-only synchronous dependency trace. Never linked into the release engine. */
#define EXTERN extern
#include "xetexd.h"
#include "phase1.h"
#include "probe-common.h"
#include <kpathsea/tex-make.h>

typedef bt_ns ns;

struct task {
    ns ready, done, used;
    unsigned input, output, reason;
    char kind;
};

static struct task *tasks;
static size_t count, capacity, picture;
static size_t *pending;
static ns start, start_cpu, tfm_wall, tfm_cpu;
static unsigned tfm_calls;
static ns fmt_start, fmt_end, fmt_work, fmt_first, fmt_wait;
static unsigned long long fmt_bytes, fmt_calls;

/* Keep linker wrappers type-checked against the configured build. */
BT_WRAP_DECL(measure_native_node);
BT_WRAP_DECL(get_native_glyph);
BT_WRAP_DECL(get_native_italic_correction);
BT_WRAP_DECL(makeXDVGlyphArrayData);
BT_WRAP_DECL(find_pic_file);
BT_WRAP_DECL(kpathsea_make_tex);
BT_WRAP_DECL(bangtex_format_read);

static void __attribute__((constructor))
begin_trace(void)
{
    start = bt_now_ns(CLOCK_MONOTONIC);
    start_cpu = bt_now_ns(CLOCK_PROCESS_CPUTIME_ID);
}

/* Slot zero denotes "no outstanding result". Never keep pointers across realloc. */
static size_t
reserve_task(char kind, unsigned input)
{
    if (count + 1 >= capacity) {
        capacity = capacity ? 2 * capacity : 4096;
        tasks = xrealloc(tasks, capacity * sizeof(*tasks));
    }
    ++count;
    tasks[count] = (struct task){0, 0, 0, input, 0, 0, kind};
    return count;
}

/* The WEB accessors return the original index, including non-native nodes.
   Copy and release are fences even when the values are about to be discarded. */
int
bttouch(int p, int reason)
{
    size_t id;
    if (pending && p >= memmin && p <= memmax && (id = pending[p - memmin])) {
        tasks[id].used = bt_now_ns(CLOCK_MONOTONIC);
        tasks[id].reason = reason;
        pending[p - memmin] = 0;
    }
    return p;
}

void
__wrap_measure_native_node(void *raw, int metrics)
{
    memoryword *node = raw;
    int p = node - zmem;
    size_t id;

    if (p < memmin || p > memmax)
        abort();
    if (!pending)
        pending = xcalloc(memmax - memmin + 1, sizeof(*pending));
    bttouch(p, 5);
    id = reserve_task('N', native_length(node) * sizeof(uint16_t));
    tasks[id].ready = bt_now_ns(CLOCK_MONOTONIC);
    __real_measure_native_node(raw, metrics);
    tasks[id].done = bt_now_ns(CLOCK_MONOTONIC);
    tasks[id].output = 3 * sizeof(integer) + native_glyph_count(node) * native_glyph_info_size;
    pending[p - memmin] = id;
}

/* These C helpers can bypass the WEB metric and glyph accessors. */
uint16_t
__wrap_get_native_glyph(void *raw, unsigned i)
{
    bttouch((memoryword *)raw - zmem, 2);
    return __real_get_native_glyph(raw, i);
}

Fixed
__wrap_get_native_italic_correction(void *raw)
{
    bttouch((memoryword *)raw - zmem, 2);
    return __real_get_native_italic_correction(raw);
}

int
__wrap_makeXDVGlyphArrayData(void *raw)
{
    bttouch((memoryword *)raw - zmem, 2);
    return __real_makeXDVGlyphArrayData(raw);
}

int
__wrap_find_pic_file(char **path, realrect *box, int type, int page)
{
    int result;
    if (picture)
        abort();
    picture = reserve_task('I', strlen((char *)nameoffile + 1) + 1 + 2 * sizeof(int));
    tasks[picture].ready = bt_now_ns(CLOCK_MONOTONIC);
    result = __real_find_pic_file(path, box, type, page);
    tasks[picture].done = bt_now_ns(CLOCK_MONOTONIC);
    tasks[picture].output = sizeof(*box) + (*path ? strlen(*path) + 1 : 0);
    return result;
}

void
btpictureused(void)
{
    if (!picture)
        abort();
    tasks[picture].used = bt_now_ns(CLOCK_MONOTONIC);
    tasks[picture].reason = 7;
    picture = 0;
}

/* Time spent in the generator path includes synchronous child processes. */
string
__wrap_kpathsea_make_tex(kpathsea k, kpse_file_format_type f, const_string n)
{
    ns wall, cpu;
    string result;
    if (f != kpse_tfm_format)
        return __real_kpathsea_make_tex(k, f, n);
    wall = bt_now_ns(CLOCK_MONOTONIC);
    cpu = bt_now_ns(CLOCK_PROCESS_CPUTIME_ID);
    result = __real_kpathsea_make_tex(k, f, n);
    tfm_cpu += bt_now_ns(CLOCK_PROCESS_CPUTIME_ID) - cpu;
    tfm_wall += bt_now_ns(CLOCK_MONOTONIC) - wall;
    ++tfm_calls;
    return result;
}

/* The only format read call site in this engine is do_undump. One stream
   is sequential. Only gaps between requests can hide later reads. */
int
__wrap_bangtex_format_read(bangtexformat stream, void *data, int bytes)
{
    ns gaps;
    ns before = bt_now_ns(CLOCK_MONOTONIC);
    int ok = __real_bangtex_format_read(stream, data, bytes);
    fmt_end = bt_now_ns(CLOCK_MONOTONIC);
    if (!fmt_calls) {
        fmt_start = before;
        fmt_first = fmt_end - before;
    }
    fmt_work += fmt_end - before;
    /* An ideal sequential reader starts at the first request and knows all
       future sizes. By request i it must have produced the whole prefix.
       A late gap cannot hide any stall already paid for an earlier prefix. */
    gaps = fmt_end - fmt_start - fmt_work;
    if (fmt_work > gaps + fmt_wait)
        fmt_wait = fmt_work - gaps;
    ++fmt_calls;
    if (ok && bytes > 0)
        fmt_bytes += (unsigned)bytes;
    return ok;
}

static void __attribute__((destructor))
end_trace(void)
{
    ns end = bt_now_ns(CLOCK_MONOTONIC);
    ns cpu = bt_now_ns(CLOCK_PROCESS_CPUTIME_ID) - start_cpu;
    size_t i;
    FILE *out = fopen(".evidence/phase1.trace", "wx");

    if (!out)
        return;
    fprintf(out, "%llu %llu %u %llu %llu %zu\n",
            end - start, cpu, tfm_calls, tfm_wall, tfm_cpu, count);
    fprintf(out, "%llu %llu %llu %llu %llu %llu\n", fmt_calls, fmt_bytes,
            fmt_work, fmt_first, fmt_end - fmt_start, fmt_wait);
    for (i = 1; i <= count; ++i) {
        struct task *t = tasks + i;
        fprintf(out, "%c %llu %llu %llu %u %u %u\n", t->kind,
                t->ready - start, t->done - start, (t->used ? t->used : end) - start,
                t->input, t->output, t->used ? t->reason : 6);
    }
    if (ferror(out) || fclose(out))
        abort();
    free(tasks);
    free(pending);
}

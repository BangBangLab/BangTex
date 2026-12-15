/* Isolated GNU ld probe. Keep filesystem I/O outside the measured interval. */
#include "bangtex-format.h"
#include "probe-common.h"

typedef bt_ns ns;
static struct sample {
    ns offset, gap, duration;
    int bytes;
} samples[65536];
static size_t count;
static ns last, offset;

BT_WRAP_DECL(bangtex_format_read);

static void
finish(void)
{
    const char *path = getenv("BANGTEX_READ_TRACE");
    FILE *out = path ? fopen(path, "wx") : NULL;
    size_t i;
    if (!out)
        abort();
    for (i = 0; i < count; i++) {
        const struct sample *s = &samples[i];
        fprintf(out, "%llu %d %llu %llu\n", s->offset, s->bytes, s->gap, s->duration);
    }
    if (ferror(out) || fclose(out))
        abort();
}

int
__wrap_bangtex_format_read(bangtexformat stream, void *p, int n)
{
    ns start, end;
    int ok;
    if (count == 0 && atexit(finish))
        abort();
    if (count >= sizeof samples / sizeof *samples)
        abort();
    start = bt_now_ns(CLOCK_MONOTONIC);
    ok = __real_bangtex_format_read(stream, p, n);
    end = bt_now_ns(CLOCK_MONOTONIC);
    if (!ok)
        abort();
    samples[count++] = (struct sample){offset, last ? start - last : 0, end - start, n};
    last = end;
    offset += n;
    return ok;
}

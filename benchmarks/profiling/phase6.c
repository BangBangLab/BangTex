/* Trace observation points, never serialize live pointers or invoke TeX. */
#define EXTERN extern
#include "xetexd.h"
#include "phase6.h"
#include "phase-trace-common.h"

typedef bt_ns ns;
static FILE *trace;
static ns start_ns, fmt_start, fmt_ns;
static int shipping;

static void __attribute__((constructor))
begin_trace(void)
{
    const char *path = getenv("BT_EDIT_TRACE");
    if (path) {
        trace = fopen(path, "a");
        if (!trace) abort();
        start_ns = bt_now_ns(CLOCK_MONOTONIC);
    }
}

/* Byte counts describe an uncompressed table-copy experiment. They do
   not include native font objects or the omitted parts of the runtime. */
static size_t
table_bytes(void)
{
    size_t words = (size_t)(lomemmax - memmin + 1) + (memend - himemmin + 1);
    return words * sizeof(*zmem) + (eqtbtop + 1) * sizeof(*zeqtb)
        + (hashtop - hashoffset + 1) * sizeof(*hash)
        + poolptr * sizeof(*strpool) + (strptr - (XETEX_TOO_BIG_CHAR - 1)) * sizeof(*strstart)
        + fmemptr * sizeof(*fontinfo) + (saveptr + 1) * sizeof(*savestack)
        + (inputptr + 1) * sizeof(*inputstack) + (nestptr + 1) * sizeof(*nest);
}

void
btphase(int event, int argument)
{
    int i, mask = 0;
    if (!trace) return;
    if (event == BT_EV_SHIP_START) shipping = 1;
    for (i = 0; i < 16; ++i)
        if (writeopen[i]) mask |= 1 << i;
    fprintf(trace, "[%llu,\"%s\",%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,"
            "%d,%d,%d,%d,%d,%d,%d,%zu,\"",
            bt_now_ns(CLOCK_MONOTONIC) - start_ns, bt_phase_event_names[event], argument, inopen, line, totalpages,
            dvioffset + dviptr, lastbop, inputptr, paramptr, curlevel, curgroup,
            saveptr, condptr != -268435455, nestptr, curlist.modefield, pagecontents,
            outputactive, insertpenalties, fontptr, mask, shipping, history, table_bytes());
    if (event == BT_EV_INPUT)
        bt_write_pool_str_json(trace, fullsourcefilenamestack[inopen]);
    fputs("\"]\n", trace);
    if (event == BT_EV_SHIP_OUT) shipping = 0;
}

BT_WRAP_DECL(input_line);
int
__wrap_input_line(UFILE *f)
{
    if (trace && inopen == 1 && f == inputfile[1])
        btphase(BT_EV_LINE, 0);
    return __real_input_line(f);
}

BT_WRAP_DECL(bangtex_format_open);
bangtexformat
__wrap_bangtex_format_open(FILE *f, enum bangtex_format_mode mode)
{
    if (trace && mode == BANGTEX_FMT_READ) fmt_start = bt_now_ns(CLOCK_MONOTONIC);
    return __real_bangtex_format_open(f, mode);
}

BT_WRAP_DECL(bangtex_format_close);
int
__wrap_bangtex_format_close(bangtexformat *handle)
{
    int result = __real_bangtex_format_close(handle);
    if (trace && fmt_start) {
        fmt_ns = bt_now_ns(CLOCK_MONOTONIC) - fmt_start;
        fmt_start = 0;
    }
    return result;
}

static void __attribute__((destructor))
end_trace(void)
{
    if (!trace) return;
    fprintf(trace, "{\"end_ns\":%llu,\"format_ns\":%llu}\n",
            bt_now_ns(CLOCK_MONOTONIC) - start_ns, fmt_ns);
    if (ferror(trace) || fclose(trace)) abort();
}

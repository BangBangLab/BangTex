/* Diagnostic link only. Time nested operations without examining TeX pointers
   before the first input or after teardown. */
#define EXTERN extern
#include "xetexd.h"
#include "phase6.h"
#include "phase-trace-common.h"

static FILE *trace;
static int format_reading;

static void __attribute__((constructor))
begin_trace(void)
{
    const char *path = getenv("BT_PREAMBLE_TRACE");
    if (path) {
        trace = fopen(path, "w");
        if (!trace) abort();
    }
}

void
btphase(int event, int argument)
{
    if (!trace) return;
    fprintf(trace, "[%llu,\"%s\",%d,%d,%d,\"",
            bt_now_ns(CLOCK_MONOTONIC),
            bt_phase_event_names[event], argument, inopen, line);
    if (event == BT_EV_INPUT)
        bt_write_pool_str_json(trace, fullsourcefilenamestack[inopen]);
    fputs("\"]\n", trace);
}

BT_WRAP_DECL(input_line);
int
__wrap_input_line(UFILE *f)
{
    if (trace && inopen == 1 && f == inputfile[1]) btphase(BT_EV_LINE, 0);
    return __real_input_line(f);
}

BT_WRAP_DECL(bangtex_format_open);
bangtexformat
__wrap_bangtex_format_open(FILE *f, enum bangtex_format_mode mode)
{
    bangtexformat handle;
    if (mode == BANGTEX_FMT_READ) {
        format_reading = 1;
        btphase(BT_EV_FORMAT, 1);
    }
    handle = __real_bangtex_format_open(f, mode);
    if (mode == BANGTEX_FMT_READ && !handle) {
        format_reading = 0;
        btphase(BT_EV_FORMAT, -1);
    }
    return handle;
}

BT_WRAP_DECL(bangtex_format_close);
int
__wrap_bangtex_format_close(bangtexformat *handle)
{
    int closing = format_reading && handle && *handle;
    int result = __real_bangtex_format_close(handle);
    if (closing) {
        format_reading = 0;
        btphase(BT_EV_FORMAT, result ? 0 : -1);
    }
    return result;
}

/* 1 enters a span, 0 and -1 leave on success and failure respectively. */
#define WRAP(id, type, fn, params, args) \
    BT_WRAP_DECL(fn); \
    type __wrap_##fn params { \
        type value; \
        btphase(id, 1); \
        value = __real_##fn args; \
        btphase(id, value ? 0 : -1); \
        return value; \
    }
WRAP(BT_EV_RELOAD, boolean, bangtex_reload_native_fonts, (void), ())
WRAP(BT_EV_FONT, void *, findnativefont, (unsigned char *name, integer size), (name, size))
WRAP(BT_EV_LOOKUP, string, kpse_find_file, (const_string s, kpse_file_format_type f, boolean m), (s,f,m))
WRAP(BT_EV_LOOKUP, string, kpse_find_installed_tfm, (const_string s), (s))

static void __attribute__((destructor))
end_trace(void)
{
    if (trace && (ferror(trace) || fclose(trace))) abort();
}

/* Shared event table and strpool JSON serializer for Phase 6/7/8 probes.
   Include after xetexd.h and phase6.h. */
#ifndef BANGTEX_PHASE_TRACE_COMMON_H
#define BANGTEX_PHASE_TRACE_COMMON_H

#include "probe-common.h"
#include <stdio.h>

enum bt_phase_event {
    BT_EV_UNUSED = 0,
    BT_EV_INPUT = 1,
    BT_EV_LEAVE = 2,
    BT_EV_PARAGRAPH = 3,
    BT_EV_PAGE_BREAK = 4,
    BT_EV_SHIP_OUT = 5,
    BT_EV_WRITE = 6,
    BT_EV_OPEN = 7,
    BT_EV_CLOSE = 8,
    BT_EV_READ = 9,
    BT_EV_PSEUDO = 10,
    BT_EV_ERROR = 11,
    BT_EV_LINE = 12,
    BT_EV_SHIP_START = 13,
    BT_EV_FINISH = 14,
    BT_EV_CALENDAR = 15,
    BT_EV_TIMER = 16,
    BT_EV_RANDOM = 17,
    BT_EV_FILETIME = 18,
    BT_EV_OPENIN = 19,
    BT_EV_SPECIAL = 20,
    BT_EV_FORMAT = 21,
    BT_EV_RELOAD = 22,
    BT_EV_FONT = 23,
    BT_EV_LOOKUP = 24
};

static const char *const bt_phase_event_names[] = {
    "unused", "input", "leave", "paragraph", "page_break", "ship_out",
    "write", "open", "close", "read", "pseudo", "error", "line",
    "ship_start", "finish", "calendar", "timer", "random", "filetime",
    "openin", "special", "format", "reload", "font", "lookup"
};

static inline void
bt_write_pool_str_json(FILE *out, strnumber raw_str)
{
    strnumber s = raw_str - XETEX_TOO_BIG_CHAR;
    poolpointer i;
    if (s < 0 || s >= strptr - XETEX_TOO_BIG_CHAR)
        abort();
    for (i = strstart[s]; i < strstart[s + 1]; ++i) {
        unsigned int ch = strpool[i];
        if (ch < 32 || ch >= 127 || ch == '"' || ch == '\\')
            fprintf(out, "\\u%04x", ch);
        else
            putc(ch, out);
    }
}

#endif

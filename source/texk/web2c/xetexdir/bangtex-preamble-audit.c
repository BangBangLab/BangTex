/* Opt-in JSONL side-effect auditor for BangTex preamble dumping.
   Only opens its output file when BANGTEX_PREAMBLE_AUDIT is set. */
#define EXTERN extern
#include "xetexd.h"
#include "bangtex-preamble-audit.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int bangtex_preamble_audit_active = 0;

static FILE *audit_fp = NULL;

static void
audit_cleanup (void)
{
    if (audit_fp != NULL) {
        fclose (audit_fp);
        audit_fp = NULL;
    }
    bangtex_preamble_audit_active = 0;
}

static void
write_json_escaped (FILE *fp, const char *s)
{
    const unsigned char *p = (const unsigned char *) s;
    fputc ('"', fp);
    while (*p) {
        unsigned char c = *p++;
        if (c == '"' || c == '\\') {
            fputc ('\\', fp);
            fputc ((int) c, fp);
        } else if (c == '\n') {
            fputs ("\\n", fp);
        } else if (c == '\r') {
            fputs ("\\r", fp);
        } else if (c == '\t') {
            fputs ("\\t", fp);
        } else if (c < 0x20) {
            fprintf (fp, "\\u%04x", (unsigned int) c);
        } else {
            fputc ((int) c, fp);
        }
    }
    fputc ('"', fp);
}

static char *
current_source_utf8 (void)
{
    strnumber s;
    if (inopen <= 0 || fullsourcefilenamestack == NULL)
        return NULL;
    s = fullsourcefilenamestack[inopen];
    if (s <= 0)
        return NULL;
    return gettexstring (s);
}

void
bangtex_preamble_audit_init (void)
{
    const char *path;
    if (audit_fp != NULL)
        return;
    path = getenv ("BANGTEX_PREAMBLE_AUDIT");
    if (!path || !*path)
        return;
    audit_fp = fopen (path, "w");
    if (!audit_fp)
        return;
    bangtex_preamble_audit_active = 1;
    (void) atexit (audit_cleanup);
}

void
bangtex_preamble_audit_event (int kind, int a, int b)
{
    const char *name;
    char *src;

    if (!bangtex_preamble_audit_active || audit_fp == NULL)
        return;

    switch (kind) {
    case BANGTEX_AUDIT_CLOCK:         name = "clock"; break;
    case BANGTEX_AUDIT_ELAPSED:       name = "elapsed"; break;
    case BANGTEX_AUDIT_RANDOM:        name = "random"; break;
    case BANGTEX_AUDIT_CREATIONDATE:  name = "creationdate"; break;
    case BANGTEX_AUDIT_FILEMODDATE:   name = "filemoddate"; break;
    case BANGTEX_AUDIT_OPENIN:        name = "openin"; break;
    case BANGTEX_AUDIT_OPENOUT:       name = "openout"; break;
    case BANGTEX_AUDIT_WRITE:         name = "write"; break;
    case BANGTEX_AUDIT_UNSAFE_MODE:   name = "unsafe_mode"; break;
    case BANGTEX_AUDIT_PAGE_NONEMPTY: name = "page_nonempty"; break;
    case BANGTEX_AUDIT_OPEN_WRITE:    name = "open_write_stream"; break;
    case BANGTEX_AUDIT_PAGE_NODE:     name = "page_unsafe_node"; break;
    case BANGTEX_AUDIT_CONTRIB_NODE:  name = "contrib_unsafe_node"; break;
    case BANGTEX_AUDIT_OPEN_READ:     name = "open_read_stream"; break;
    case BANGTEX_AUDIT_DEFERRED_WR:   name = "contrib_deferred_write"; break;
    default:                          name = "unknown"; break;
    }

    src = current_source_utf8 ();
    fprintf (audit_fp, "{\"event\":\"%s\",\"a\":%d,\"b\":%d,\"line\":%d,\"file\":",
             name, a, b, (int) line);
    write_json_escaped (audit_fp, src ? src : "");
    if (kind == BANGTEX_AUDIT_OPENIN || kind == BANGTEX_AUDIT_OPENOUT) {
        fputs (",\"path\":", audit_fp);
        write_json_escaped (audit_fp,
                            (nameoffile && nameoffile[1])
                                ? (const char *) (nameoffile + 1)
                                : "");
    }
    fputs ("}\n", audit_fp);
    fflush (audit_fp);
    if (src)
        free (src);
}

void
bangtex_preamble_audit_special (int pool_start, int pool_end)
{
    int i;
    if (!bangtex_preamble_audit_active || audit_fp == NULL)
        return;
    fputs ("{\"event\":\"contrib_special\",\"text\":\"", audit_fp);
    for (i = pool_start; i < pool_end; i++) {
        unsigned int ch = (unsigned int) strpool[i];
        if (ch == '"' || ch == '\\') {
            fputc ('\\', audit_fp);
            fputc ((int) ch, audit_fp);
        } else if (ch == '\n') {
            fputs ("\\n", audit_fp);
        } else if (ch == '\r') {
            fputs ("\\r", audit_fp);
        } else if (ch == '\t') {
            fputs ("\\t", audit_fp);
        } else if (ch < 0x20 || ch > 0x7e) {
            fprintf (audit_fp, "\\u%04x", ch & 0xffffU);
        } else {
            fputc ((int) ch, audit_fp);
        }
    }
    fputs ("\"}\n", audit_fp);
    fflush (audit_fp);
}

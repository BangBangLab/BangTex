/* Inclusive wall times. Diagnostic link only, synchronous format input. */
#define EXTERN extern
#include "xetexd.h"
#include "XeTeXLayoutInterface.h"
#include "probe-common.h"
#include <kpathsea/line.h>
#include <zlib.h>

typedef bt_ns ns;
struct interval { ns start, elapsed, calls; };
enum stage {
    INIT_DB, DATABASE, INSERT, READ_LINE, DIRECTORY, FIND, CONFIG, LIST,
    FONT_NAME, FACE, RELOAD, UNDUMP, READ, INFLATE, STAGES
};
static const char *names[] = {
    "init_db", "ls_R", "insert", "read_line", "directory", "find",
    "FcInit", "FcFontList", "font_name", "FT_New_Face", "reload",
    "undump", "read", "inflate"
};
static struct interval counters[STAGES];
static ns epoch, primary, body, fmt_begin, fmt_end;
static int split;
static ns now(void)
{
    return bt_now_ns(CLOCK_MONOTONIC);
}
static void record(int id, ns start)
{
    counters[id].elapsed += now() - start;
    ++counters[id].calls;
}
static void __attribute__((constructor)) begin_trace(void)
{
    const char *s = getenv("BT_BODY_LINE");
    split = s ? atoi(s) : 0;
    epoch = now();
}

/* Only db.c and pathsearch.c use -finstrument-functions. These functions
   cannot recurse. The static symbols are made global on the test objects. */
extern void db_build(void), dir_cache_get(void);
extern void kpathsea_init_db(kpathsea);
static int stage(void *fn)
{
    if (fn == db_build) return DATABASE;
    if (fn == dir_cache_get) return DIRECTORY;
    if (fn == kpathsea_init_db) return INIT_DB;
    return -1;
}
void __cyg_profile_func_enter(void *fn, void *from)
{
    int id = stage(fn);
    if (id >= 0) counters[id].start = now();
}
void __cyg_profile_func_exit(void *fn, void *from)
{
    int id = stage(fn);
    if (id >= 0) {
        record(id, counters[id].start);
        counters[id].start = 0;
    }
}

#define TIMED(id, result, fn, params, args) \
    BT_WRAP_DECL(fn); \
    result __wrap_##fn params { \
        ns start = now(); \
        result value = __real_##fn args; \
        record(id, start); \
        return value; \
    }
TIMED(READ, int, bangtex_format_read, (bangtexformat f, void *p, int n), (f,p,n))
TIMED(INFLATE, int, inflate, (z_streamp z, int flag), (z,flag))
TIMED(RELOAD, boolean, bangtex_reload_native_fonts, (void), ())
TIMED(CONFIG, FcBool, FcInit, (void), ())
TIMED(LIST, FcFontSet *, FcFontList, (FcConfig *c, FcPattern *p, FcObjectSet *o), (c,p,o))
TIMED(FONT_NAME, PlatformFontRef, findFontByName, (const char *s, char *v, double z), (s,v,z))
TIMED(FACE, FT_Error, FT_New_Face, (FT_Library l, const char *p, FT_Long i, FT_Face *f), (l,p,i,f))
TIMED(FIND, string, kpse_find_file,
      (const_string s, kpse_file_format_type f, boolean m), (s,f,m))
TIMED(FIND, string, kpse_find_installed_tfm, (const_string s), (s))

extern void __wrap_hash_insert_normalized(hash_table_type *, const_string, const_string);
extern void __real_hash_insert_normalized(hash_table_type *, const_string, const_string);
void __wrap_hash_insert_normalized(hash_table_type *t, const_string k, const_string v)
{
    ns start = now();
    __real_hash_insert_normalized(t,k,v);
    if (counters[DATABASE].start) record(INSERT, start);
}
extern void __real_hash_insert_db(hash_table_type *, hash_element_type **, const_string,
                                  size_t, const_string, union hash_db_block **);
void __wrap_hash_insert_db(hash_table_type *t, hash_element_type **tails, const_string k,
                           size_t len, const_string v, union hash_db_block **blocks)
{
    ns start = now();
    __real_hash_insert_db(t,tails,k,len,v,blocks);
    if (counters[DATABASE].start) record(INSERT, start);
}
BT_WRAP_DECL(read_line);
char *__wrap_read_line(FILE *f)
{
    ns start = now();
    char *s = __real_read_line(f);
    if (counters[DATABASE].start) record(READ_LINE, start);
    return s;
}
BT_WRAP_DECL(do_undump);
void __wrap_do_undump(char *p, int size, int n, bangtexformat f)
{
    ns start = now();
    if (!fmt_begin) fmt_begin = start;
    __real_do_undump(p,size,n,f);
    record(UNDUMP, start);
    fmt_end = now();
}
BT_WRAP_DECL(input_line);
int __wrap_input_line(UFILE *f)
{
    if (inopen == 1 && f == inputfile[1]) {
        if (!primary) primary = now();
        if (!body && line == split) body = now();
    }
    return __real_input_line(f);
}
static void __attribute__((destructor)) report(void)
{
    ns end = now();
    int i;
    FILE *out = fopen(".evidence/phase4.jsonl", "a");
    if (!out) return;
    fprintf(out, "{\"wall_ns\":%llu,\"ready_ns\":%llu,\"preamble_ns\":%llu,"
            "\"body_and_exit_ns\":%llu,\"fmt_span_ns\":%llu",
            end-epoch, primary ? primary-epoch : 0,
            body ? body-primary : 0, body ? end-body : 0, fmt_end-fmt_begin);
    for (i = 0; i < STAGES; ++i)
        fprintf(out, ",\"%s\":{\"calls\":%llu,\"ns\":%llu}", names[i],
                counters[i].calls, counters[i].elapsed);
    fputs("}\n", out);
    if (ferror(out) || fclose(out)) abort();
}

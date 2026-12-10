/* Linux diagnostic build only: time existing calls without changing their results. */
#include <stdint.h>
#include <stdio.h>
#include <time.h>
#include <fontconfig/fontconfig.h>
#include <ft2build.h>
#include FT_FREETYPE_H
#include <kpathsea/tex-make.h>

static unsigned in_lookup;
static struct counter { unsigned calls; double seconds; } lookup, fonts, named_face, metadata, tfm;
static int patterns;

static double now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + 1e-9 * t.tv_nsec;
}

extern FcPattern *__real_findFontByName(const char *, char *, double);
FcPattern *__wrap_findFontByName(const char *s, char *v, double z)
{
    double t = now();
    FcPattern *r;
    ++in_lookup;
    r = __real_findFontByName(s, v, z);
    --in_lookup;
    ++lookup.calls;
    lookup.seconds += now() - t;
    return r;
}

extern FcFontSet *__real_FcFontList(FcConfig *, FcPattern *, FcObjectSet *);
FcFontSet *__wrap_FcFontList(FcConfig *c, FcPattern *p, FcObjectSet *o)
{
    double t = now();
    FcFontSet *r = __real_FcFontList(c, p, o);
    ++fonts.calls;
    fonts.seconds += now() - t;
    if (r) patterns = r->nfont;
    return r;
}

extern FT_Error __real_FT_New_Face(FT_Library, const char *, FT_Long, FT_Face *);
FT_Error __wrap_FT_New_Face(FT_Library l, const char *p, FT_Long i, FT_Face *f)
{
    double t;
    FT_Error r;
    if (!in_lookup) return __real_FT_New_Face(l, p, i, f);
    t = now();
    r = __real_FT_New_Face(l, p, i, f);
    ++named_face.calls;
    named_face.seconds += now() - t;
    return r;
}

extern void *__real_createFont(FcPattern *, int32_t);
void *__wrap_createFont(FcPattern *p, int32_t s)
{
    double t;
    void *r;
    if (!in_lookup) return __real_createFont(p, s);
    t = now();
    r = __real_createFont(p, s);
    ++metadata.calls;
    metadata.seconds += now() - t;
    return r;
}

extern string __real_kpathsea_make_tex(kpathsea, kpse_file_format_type, const_string);
string __wrap_kpathsea_make_tex(kpathsea k, kpse_file_format_type f, const_string n)
{
    double t;
    string r;
    if (f != kpse_tfm_format) return __real_kpathsea_make_tex(k, f, n);
    t = now();
    r = __real_kpathsea_make_tex(k, f, n);
    ++tfm.calls;
    tfm.seconds += now() - t;
    return r;
}

__attribute__((destructor)) static void report(void)
{
    fprintf(stderr, "\nFONTFIND %u %.6f %u %.6f %d %u %.6f %u %.6f %u %.6f\n",
            lookup.calls, lookup.seconds, fonts.calls, fonts.seconds, patterns,
            named_face.calls, named_face.seconds, metadata.calls, metadata.seconds,
            tfm.calls, tfm.seconds);
}

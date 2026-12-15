/* Linux diagnostic build only: time existing calls without changing their results. */
#define EXTERN extern
#include "xetexd.h"
#include "XeTeXLayoutInterface.h"
#include "probe-common.h"
#include <kpathsea/tex-make.h>

static unsigned in_lookup;
static struct counter { unsigned calls; double seconds; } lookup, fonts, named_face, metadata, tfm;
static int patterns;

static double now(void)
{
    return 1e-9 * (double)bt_now_ns(CLOCK_MONOTONIC);
}

BT_WRAP_DECL(findFontByName);
PlatformFontRef __wrap_findFontByName(const char *s, char *v, double z)
{
    double t = now();
    PlatformFontRef r;
    ++in_lookup;
    r = __real_findFontByName(s, v, z);
    --in_lookup;
    ++lookup.calls;
    lookup.seconds += now() - t;
    return r;
}

BT_WRAP_DECL(FcFontList);
FcFontSet *__wrap_FcFontList(FcConfig *c, FcPattern *p, FcObjectSet *o)
{
    double t = now();
    FcFontSet *r = __real_FcFontList(c, p, o);
    ++fonts.calls;
    fonts.seconds += now() - t;
    if (r) patterns = r->nfont;
    return r;
}

BT_WRAP_DECL(FT_New_Face);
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

BT_WRAP_DECL(createFont);
XeTeXFont __wrap_createFont(PlatformFontRef p, Fixed s)
{
    double t;
    XeTeXFont r;
    if (!in_lookup) return __real_createFont(p, s);
    t = now();
    r = __real_createFont(p, s);
    ++metadata.calls;
    metadata.seconds += now() - t;
    return r;
}

BT_WRAP_DECL(kpathsea_make_tex);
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

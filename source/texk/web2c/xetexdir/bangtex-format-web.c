/* Main-thread Web2C adapter. The interpreter owns the selected filename,
   search path, recorder, error policy and the single live format handle. */
#define EXTERN extern
#include "xetexd.h"
#include "bangtex-zygote.h"

/* A range check or a fatal read error can exit before WEB reaches w_close.
   Only one format file (fmtfile) can be live, including during -ini. */
static void
bangtex_format_cleanup (void)
{
  bangtex_format_close (&DUMP_FILE);
}

static boolean
bangtex_w_adopt (bangtexformat *f, FILE *fp, enum bangtex_format_mode mode)
{
  static boolean registered = false;
  *f = bangtex_format_open (fp, mode);
  if (*f == NULL)
    return false;
  if (!registered) {
    if (atexit (bangtex_format_cleanup) != 0) {
      bangtex_format_close (f);
      return false;
    }
    registered = true;
  }
  return true;
}

boolean
bangtex_w_open_in (bangtexformat *f)
{
  FILE *fp = NULL;
  if (!open_input (&fp, DUMP_FORMAT, FOPEN_RBIN_MODE))
    return false;
  bangtex_zygote_record_loaded_fmt (fullnameoffile, fileno (fp));
  return bangtex_w_adopt (f, fp, BANGTEX_FMT_READ);
}

boolean
bangtex_w_open_out (bangtexformat *f)
{
  FILE *fp = NULL;
  const char *plain;
  if (!open_output (&fp, FOPEN_WBIN_MODE))
    return false;
  plain = getenv ("BANGTEX_PLAIN_FMT");
  return bangtex_w_adopt (f, fp, plain && STREQ (plain, "1")
                          ? BANGTEX_FMT_PLAIN : BANGTEX_FMT_GZIP);
}

void
bangtex_w_close (bangtexformat *f)
{
  if (!bangtex_format_close (f))
    FATAL1 ("Could not close format file %s", nameoffile+1);
}

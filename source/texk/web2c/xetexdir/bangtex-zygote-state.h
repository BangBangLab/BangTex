/* Process state captured before parking and restored only after fork(). */
#ifndef BANGTEX_ZYGOTE_STATE_H
#define BANGTEX_ZYGOTE_STATE_H

#include "bangtex-zygote.h"

#ifdef BANGTEX_HAVE_ZYGOTE
extern int zygote_environment_matches (char *const *env);
extern int zygote_snapshot_kpse_env (void);
extern void zygote_install_child_env (char *const *env);
#endif
#endif

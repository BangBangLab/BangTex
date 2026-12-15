/* BangTex persistent fork() CoW Zygote server and client interface. */
#ifndef BANGTEX_ZYGOTE_H
#define BANGTEX_ZYGOTE_H

#if defined(__linux__) && !defined(WIN32)
#define BANGTEX_HAVE_ZYGOTE 1
#endif

/* Wire protocol constants (little-endian framing over AF_UNIX SOCK_STREAM). */
#define BANGTEX_ZYGOTE_MAGIC          "BTZG"
#define BANGTEX_ZYGOTE_RESP_MAGIC     "BTZR"
#define BANGTEX_ZYGOTE_VERSION        1U

#define BANGTEX_ZYGOTE_CMD_RUN        1U
#define BANGTEX_ZYGOTE_CMD_PING       2U
#define BANGTEX_ZYGOTE_CMD_SHUTDOWN   3U

#define BANGTEX_ZYGOTE_RESP_EXITED    1U
#define BANGTEX_ZYGOTE_RESP_SIGNALED  2U
#define BANGTEX_ZYGOTE_RESP_REJECT    3U
#define BANGTEX_ZYGOTE_RESP_ERROR     4U
#define BANGTEX_ZYGOTE_RESP_PONG      5U

#define BANGTEX_ZYGOTE_REJECT_ENV       1U
#define BANGTEX_ZYGOTE_REJECT_FMT       2U
#define BANGTEX_ZYGOTE_REJECT_PROGNAME  3U
#define BANGTEX_ZYGOTE_REJECT_OPTION    4U
#define BANGTEX_ZYGOTE_REJECT_CWD       5U
#define BANGTEX_ZYGOTE_REJECT_PROTOCOL  6U

#ifdef __cplusplus
extern "C" {
#endif

/* Predicates and parking point called from WEB (via xetex.h / xetex.ch). */
extern int bangtex_zygote_warmup_p (void);
extern int bangtex_zygote_child_p (void);
extern int bangtex_zygote_park (int dumped_interaction);

/* Early client entry point called from main() before maininit(). */
extern void bangtex_zygote_maybe_client (int *argc_p, char ***argv_p);

/* Server option setters called from parse_options() / maininit(). */
extern void bangtex_zygote_set_serve_socket (const char *path);
extern void bangtex_zygote_set_ready_fd (int fd);
extern void bangtex_zygote_set_idle_timeout (int seconds);
extern void bangtex_zygote_set_max_jobs (int max_jobs);
extern void bangtex_zygote_set_no_font_prewarm (int flag);
extern const char *bangtex_zygote_get_serve_socket (void);

/* Startup env snapshot and loaded format identity helpers. */
extern void bangtex_zygote_snapshot_startup_env (void);
extern void bangtex_zygote_record_loaded_fmt (const char *path, int fd);
extern int bangtex_zygote_verify_loaded_fmt (const char *resolved_path);

/* Implemented in lib/texmfmp.c (XeTeX build) to validate and reset per-request state. */
extern int bangtex_zygote_child_validate (int req_argc, char **req_argv,
                                          unsigned int *reject_reason);
extern void bangtex_zygote_child_commit (int req_argc, char **req_argv,
                                         int dumped_interaction);

/* Implemented in XeTeXLayoutInterface.cpp to warm Fontconfig/FreeType/ICU. */
extern void bangtex_prewarm_font_manager (void);

#ifdef __cplusplus
}
#endif

#endif /* BANGTEX_ZYGOTE_H */

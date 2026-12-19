/* Format identity and process environment at the Zygote fork boundary. */

#if defined(__linux__) && !defined(WIN32)
#define _GNU_SOURCE
#endif

#include "bangtex-zygote-state.h"

#ifdef BANGTEX_HAVE_ZYGOTE

#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

#define ARRAY_SIZE(a) (sizeof (a) / sizeof ((a)[0]))

/* Environment variables whose values are baked into Kpathsea cnf/ls-R,
   Fontconfig, or Web2C startup array allocations before load_fmt_file().
   If a request alters any of these, the Zygote rejects so the client can
   fall back cleanly to a cold start or a matching Zygote instance. */
static const char *const immutable_env_keys[] = {
    "TEXMFCNF",
    "TEXMFDBS",
    "TEXMF",
    "TEXMFDIST",
    "TEXMFMAIN",
    "TEXMFLOCAL",
    "TEXMFHOME",
    "TEXMFVAR",
    "TEXMFCONFIG",
    "TEXMFSYSCONFIG",
    "TEXMFSYSVAR",
    "TEXFORMATS",
    "TEXMFROOT",
    "SELFAUTOLOC",
    "SELFAUTODIR",
    "SELFAUTOPARENT",
    "SELFAUTOGRANDPARENT",
    "BANGTEX_FAST_LSR",
    "BANGTEX_EQTB_COW",
    "BANGTEX_PREAMBLE_RECORD",
    "BANGTEX_PREAMBLE_AUDIT",
    "KPATHSEA_DEBUG",
    "KPATHSEA_DEBUG_OUTPUT",
    "FONTCONFIG_FILE",
    "FONTCONFIG_PATH",
    "FONTCONFIG_SYSROOT",
    "XDG_CONFIG_HOME",
    "XDG_CACHE_HOME",
    "HOME",
    "max_print_line",
    "error_line",
    "half_error_line",
    "buf_size",
    "pool_size",
    "main_memory",
    "extra_mem_top",
    "extra_mem_bot",
    "font_mem_size",
    "font_max",
    "hash_extra",
    "trie_size",
    "hyph_size",
    "save_size",
    "stack_size",
    "param_size",
    "nest_size",
    "max_strings",
    "strings_free",
    "string_vacancies",
    "pool_free",
    "expand_depth",
    "max_in_open",
    "dvi_buf_size",
};

static struct {
    size_t key_len;
    char *value;
} startup_env[ARRAY_SIZE (immutable_env_keys)];
static int startup_env_ready;

void
bangtex_zygote_snapshot_startup_env (void)
{
    size_t i;
    if (startup_env_ready)
        return;
    for (i = 0; i < ARRAY_SIZE (immutable_env_keys); i++) {
        const char *key = immutable_env_keys[i];
        const char *value = getenv (key);
        startup_env[i].key_len = strlen (key);
        if (value) {
            startup_env[i].value = strdup (value);
            if (!startup_env[i].value)
                return;
        }
    }
    startup_env_ready = 1;
}

int
zygote_environment_matches (char *const *env)
{
    size_t i;
    if (!startup_env_ready)
        return 0;
    for (i = 0; i < ARRAY_SIZE (immutable_env_keys); i++) {
        const char *key = immutable_env_keys[i];
        size_t len = startup_env[i].key_len;
        const char *value = startup_env[i].value;
        const char *found = NULL;
        int j;
        for (j = 0; env[j]; j++) {
            if (strncmp (env[j], key, len) == 0 && env[j][len] == '=') {
                found = env[j] + len + 1;
                break;
            }
        }
        if (value ? (!found || strcmp (found, value) != 0) : found != NULL)
            return 0;
    }
    return 1;
}

/* Kpathsea/Web2C startup env vars injected after maininit() begins; must be
   restored in the child after clearenv()+req_env so $SELFAUTODIR/$progname/$engine
   continue to expand in texmf.cnf path rules. */
static const char *const kpse_self_env_keys[] = {
    "SELFAUTOLOC",
    "SELFAUTODIR",
    "SELFAUTOPARENT",
    "SELFAUTOGRANDPARENT",
    "progname",
    "engine",
};
static char *kpse_self_env_values[ARRAY_SIZE (kpse_self_env_keys)];

int
zygote_snapshot_kpse_env (void)
{
    size_t i;
    for (i = 0; i < ARRAY_SIZE (kpse_self_env_keys); i++) {
        const char *value = getenv (kpse_self_env_keys[i]);
        if (value) {
            kpse_self_env_values[i] = strdup (value);
            if (!kpse_self_env_values[i])
                return 0;
        }
    }
    return 1;
}

void
zygote_install_child_env (char *const *env)
{
    size_t i;
    (void) clearenv ();
    for (i = 0; env[i]; i++)
        (void) putenv (env[i]);
    for (i = 0; i < ARRAY_SIZE (kpse_self_env_keys); i++) {
        if (kpse_self_env_values[i])
            (void) setenv (kpse_self_env_keys[i], kpse_self_env_values[i], 1);
    }
    tzset ();
}

static struct stat loaded_fmt;
static int loaded_fmt_valid;

void
bangtex_zygote_record_loaded_fmt (const char *path, int fd)
{
    (void) path;
    loaded_fmt_valid = fd >= 0 && fstat (fd, &loaded_fmt) == 0;
}

int
bangtex_zygote_verify_loaded_fmt (const char *resolved_path)
{
    struct stat st;
    if (!loaded_fmt_valid || !resolved_path || !*resolved_path ||
        stat (resolved_path, &st) != 0)
        return 0;
    return st.st_dev == loaded_fmt.st_dev
        && st.st_ino == loaded_fmt.st_ino
        && st.st_size == loaded_fmt.st_size
        && st.st_mtim.tv_sec == loaded_fmt.st_mtim.tv_sec
        && st.st_mtim.tv_nsec == loaded_fmt.st_mtim.tv_nsec;
}

#else
void bangtex_zygote_snapshot_startup_env (void) {}
void bangtex_zygote_record_loaded_fmt (const char *path, int fd) { (void) path; (void) fd; }
int bangtex_zygote_verify_loaded_fmt (const char *resolved_path) { (void) resolved_path; return 0; }
#endif

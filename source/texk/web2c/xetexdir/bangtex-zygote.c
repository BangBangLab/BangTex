/* BangTex persistent fork() CoW Zygote server and client.
   Single-threaded before every fork(); communicates over a private 0600
   AF_UNIX SOCK_STREAM socket using SCM_RIGHTS to forward stdio descriptors. */

#if defined(__linux__) && !defined(WIN32)
#define _GNU_SOURCE
#endif

#include "bangtex-zygote.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef BANGTEX_HAVE_ZYGOTE

#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

extern char **environ;

#define ZYGOTE_HEADER_BYTES      16
#define ZYGOTE_RESP_BYTES        12
#define ZYGOTE_MAX_PAYLOAD       (4U * 1024U * 1024U)
#define ZYGOTE_MAX_ARGC          16384U
#define ZYGOTE_MAX_ENVC          16384U
#define ZYGOTE_DEFAULT_MAX_JOBS  16
#define ZYGOTE_LIMIT_MAX_JOBS    128
#define ZYGOTE_RECV_TIMEOUT_SEC  5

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
    NULL
};

struct env_snapshot_entry {
    const char *key;
    size_t key_len;
    int present;
    char *value;
};

struct zygote_request {
    uint32_t umask_val;
    char *cwd;
    int argc;
    char **argv;
    int envc;
    char **env;
    unsigned char *raw_buf;
};

struct worker_slot {
    pid_t pid;
    int client_fd;
    int reject_fd;
    int canceled;
};

static char *g_serve_socket = NULL;
static int g_ready_fd = -1;
static int g_idle_timeout = 0;
static int g_max_jobs = ZYGOTE_DEFAULT_MAX_JOBS;
static int g_no_font_prewarm = 0;

static int g_warmup_active = 0;
static int g_child_active = 0;

static int g_loaded_fmt_valid = 0;
static dev_t g_loaded_fmt_dev = 0;
static ino_t g_loaded_fmt_ino = 0;
static off_t g_loaded_fmt_size = 0;
static time_t g_loaded_fmt_mtime = 0;
static long g_loaded_fmt_mtime_nsec = 0;

static struct env_snapshot_entry *g_env_snapshot = NULL;
static size_t g_env_snapshot_count = 0;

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
    NULL
};
static char *g_kpse_self_env_vals[6] = { NULL, NULL, NULL, NULL, NULL, NULL };

static void
snapshot_kpse_self_env (void)
{
    size_t i;
    for (i = 0; kpse_self_env_keys[i] != NULL; i++) {
        const char *v = getenv (kpse_self_env_keys[i]);
        free (g_kpse_self_env_vals[i]);
        g_kpse_self_env_vals[i] = v ? strdup (v) : NULL;
    }
}

static void
restore_kpse_self_env (void)
{
    size_t i;
    for (i = 0; kpse_self_env_keys[i] != NULL; i++) {
        if (g_kpse_self_env_vals[i] != NULL)
            (void) setenv (kpse_self_env_keys[i], g_kpse_self_env_vals[i], 1);
    }
}

static int g_sig_pipe[2] = { -1, -1 };
static volatile sig_atomic_t g_stop_requested = 0;

/* Little-endian serialization helpers. */
static uint32_t
read_le32 (const unsigned char *p)
{
    return ((uint32_t) p[0])
         | ((uint32_t) p[1] << 8)
         | ((uint32_t) p[2] << 16)
         | ((uint32_t) p[3] << 24);
}

static void
write_le32 (unsigned char *p, uint32_t v)
{
    p[0] = (unsigned char) (v & 0xffU);
    p[1] = (unsigned char) ((v >> 8) & 0xffU);
    p[2] = (unsigned char) ((v >> 16) & 0xffU);
    p[3] = (unsigned char) ((v >> 24) & 0xffU);
}

static uint64_t
monotonic_ms (void)
{
    struct timespec ts;
    if (clock_gettime (CLOCK_MONOTONIC, &ts) != 0)
        return 0;
    return (uint64_t) ts.tv_sec * 1000ULL + (uint64_t) (ts.tv_nsec / 1000000L);
}

static int
send_all (int fd, const void *buf, size_t len)
{
    const unsigned char *p = (const unsigned char *) buf;
    size_t sent = 0;
    while (sent < len) {
        ssize_t n = send (fd, p + sent, len - sent, MSG_NOSIGNAL);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        if (n == 0)
            return -1;
        sent += (size_t) n;
    }
    return 0;
}

static int
recv_all (int fd, void *buf, size_t len)
{
    unsigned char *p = (unsigned char *) buf;
    size_t got = 0;
    while (got < len) {
        ssize_t n = recv (fd, p + got, len - got, 0);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        if (n == 0)
            return -1;
        got += (size_t) n;
    }
    return 0;
}

static int
send_response (int fd, uint32_t kind, uint32_t code)
{
    unsigned char resp[ZYGOTE_RESP_BYTES];
    memcpy (resp, BANGTEX_ZYGOTE_RESP_MAGIC, 4);
    write_le32 (resp + 4, kind);
    write_le32 (resp + 8, code);
    return send_all (fd, resp, sizeof (resp));
}

static void
set_sock_timeout (int fd, int seconds)
{
    struct timeval tv;
    tv.tv_sec = seconds;
    tv.tv_usec = 0;
    (void) setsockopt (fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof (tv));
    (void) setsockopt (fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof (tv));
}

static void
sig_notify (int sig)
{
    int saved_errno = errno;
    char ch = (sig == SIGCHLD) ? 'C' : 'S';
    if (sig == SIGTERM || sig == SIGINT)
        g_stop_requested = 1;
    if (g_sig_pipe[1] >= 0) {
        ssize_t ignored = write (g_sig_pipe[1], &ch, 1);
        (void) ignored;
    }
    errno = saved_errno;
}

static int
install_server_signals (void)
{
    struct sigaction sa;
    int flags;

    if (pipe2 (g_sig_pipe, O_NONBLOCK | O_CLOEXEC) != 0)
        return -1;

    flags = fcntl (g_sig_pipe[0], F_GETFL, 0);
    if (flags >= 0)
        (void) fcntl (g_sig_pipe[0], F_SETFL, flags | O_NONBLOCK);

    (void) signal (SIGPIPE, SIG_IGN);

    memset (&sa, 0, sizeof (sa));
    sa.sa_handler = sig_notify;
    sigemptyset (&sa.sa_mask);
    sa.sa_flags = SA_RESTART | SA_NOCLDSTOP;
    if (sigaction (SIGCHLD, &sa, NULL) != 0)
        return -1;

    sa.sa_flags = SA_RESTART;
    if (sigaction (SIGTERM, &sa, NULL) != 0)
        return -1;
    if (sigaction (SIGINT, &sa, NULL) != 0)
        return -1;

    return 0;
}

static void
restore_child_signals (void)
{
    (void) signal (SIGPIPE, SIG_DFL);
    (void) signal (SIGCHLD, SIG_DFL);
    (void) signal (SIGTERM, SIG_DFL);
    (void) signal (SIGINT, SIG_DFL);
}

static void
drain_sig_pipe (void)
{
    char buf[64];
    while (read (g_sig_pipe[0], buf, sizeof (buf)) > 0) {
        /* drain */
    }
}

static void
ensure_stdio_open (void)
{
    int fd;
    for (fd = 0; fd <= 2; fd++) {
        if (fcntl (fd, F_GETFD) < 0 && errno == EBADF) {
            int devnull = open ("/dev/null", fd == 0 ? O_RDONLY : O_WRONLY);
            if (devnull >= 0 && devnull != fd) {
                (void) dup2 (devnull, fd);
                close (devnull);
            }
        }
    }
}

static int
install_child_stdio (int fds[3])
{
    int safe[3];
    int i;

    for (i = 0; i < 3; i++) {
        if (fds[i] < 0)
            return -1;
        if (fds[i] <= 2) {
            safe[i] = fcntl (fds[i], F_DUPFD_CLOEXEC, 3);
            if (safe[i] < 0)
                return -1;
        } else {
            safe[i] = fds[i];
        }
    }

    for (i = 0; i < 3; i++) {
        if (fds[i] <= 2 && fds[i] != safe[i])
            close (fds[i]);
    }

    for (i = 0; i < 3; i++) {
        if (dup2 (safe[i], i) < 0)
            return -1;
        close (safe[i]);
    }

    clearerr (stdin);
    clearerr (stdout);
    clearerr (stderr);
    (void) setvbuf (stdout, NULL, isatty (1) ? _IOLBF : _IOFBF, 0);
    return 0;
}

static void
free_request (struct zygote_request *req)
{
    if (!req)
        return;
    free (req->argv);
    free (req->env);
    free (req->raw_buf);
    memset (req, 0, sizeof (*req));
}

/* Parse a CMD_RUN payload in-place, inserting NUL terminators by compacting
   each length-prefixed string into a newly allocated NUL-terminated buffer. */
static int
parse_run_payload (const unsigned char *payload, uint32_t payload_len,
                   struct zygote_request *req)
{
    uint32_t pos = 0;
    uint32_t cwd_len;
    uint32_t argc_u;
    uint32_t envc_u;
    uint32_t i;
    size_t str_bytes = 0;
    unsigned char *out;
    size_t out_pos = 0;

    memset (req, 0, sizeof (*req));

    if (payload_len < 16)
        return -1;

    req->umask_val = read_le32 (payload + pos);
    pos += 4;
    cwd_len = read_le32 (payload + pos);
    pos += 4;
    if (cwd_len == 0 || cwd_len > payload_len - pos)
        return -1;
    str_bytes += (size_t) cwd_len + 1;
    pos += cwd_len;

    if (payload_len - pos < 4)
        return -1;
    argc_u = read_le32 (payload + pos);
    pos += 4;
    if (argc_u == 0 || argc_u > ZYGOTE_MAX_ARGC)
        return -1;
    for (i = 0; i < argc_u; i++) {
        uint32_t n;
        if (payload_len - pos < 4)
            return -1;
        n = read_le32 (payload + pos);
        pos += 4;
        if (n > payload_len - pos)
            return -1;
        str_bytes += (size_t) n + 1;
        pos += n;
    }

    if (payload_len - pos < 4)
        return -1;
    envc_u = read_le32 (payload + pos);
    pos += 4;
    if (envc_u > ZYGOTE_MAX_ENVC)
        return -1;
    for (i = 0; i < envc_u; i++) {
        uint32_t n;
        if (payload_len - pos < 4)
            return -1;
        n = read_le32 (payload + pos);
        pos += 4;
        if (n > payload_len - pos)
            return -1;
        str_bytes += (size_t) n + 1;
        pos += n;
    }

    if (pos != payload_len)
        return -1;

    req->raw_buf = (unsigned char *) malloc (str_bytes);
    req->argv = (char **) malloc (((size_t) argc_u + 1) * sizeof (char *));
    req->env = (char **) malloc (((size_t) envc_u + 1) * sizeof (char *));
    if (!req->raw_buf || !req->argv || !req->env) {
        free_request (req);
        return -1;
    }

    out = req->raw_buf;
    pos = 8;

    req->cwd = (char *) (out + out_pos);
    memcpy (out + out_pos, payload + pos, cwd_len);
    out[out_pos + cwd_len] = '\0';
    out_pos += (size_t) cwd_len + 1;
    pos += cwd_len;

    pos += 4; /* skip argc */
    req->argc = (int) argc_u;
    for (i = 0; i < argc_u; i++) {
        uint32_t n = read_le32 (payload + pos);
        pos += 4;
        req->argv[i] = (char *) (out + out_pos);
        memcpy (out + out_pos, payload + pos, n);
        out[out_pos + n] = '\0';
        out_pos += (size_t) n + 1;
        pos += n;
    }
    req->argv[argc_u] = NULL;

    pos += 4; /* skip envc */
    req->envc = (int) envc_u;
    for (i = 0; i < envc_u; i++) {
        uint32_t n = read_le32 (payload + pos);
        pos += 4;
        req->env[i] = (char *) (out + out_pos);
        memcpy (out + out_pos, payload + pos, n);
        out[out_pos + n] = '\0';
        out_pos += (size_t) n + 1;
        pos += n;
    }
    req->env[envc_u] = NULL;

    return 0;
}

static int
recv_header_and_fds (int fd, unsigned char hdr[ZYGOTE_HEADER_BYTES],
                     int fds[3], int *fd_count_out)
{
    size_t got = 0;
    int fd_count = 0;
    int i;

    for (i = 0; i < 3; i++)
        fds[i] = -1;

    while (got < ZYGOTE_HEADER_BYTES) {
        struct msghdr msg;
        struct iovec iov;
        union {
            char buf[CMSG_SPACE (sizeof (int) * 8)];
            struct cmsghdr align;
        } ctrl;
        ssize_t n;
        struct cmsghdr *cmsg;

        memset (&msg, 0, sizeof (msg));
        memset (&ctrl, 0, sizeof (ctrl));
        iov.iov_base = hdr + got;
        iov.iov_len = ZYGOTE_HEADER_BYTES - got;
        msg.msg_iov = &iov;
        msg.msg_iovlen = 1;
        msg.msg_control = ctrl.buf;
        msg.msg_controllen = sizeof (ctrl.buf);

        n = recvmsg (fd, &msg, MSG_CMSG_CLOEXEC);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            goto fail;
        }
        if (n == 0)
            goto fail;
        got += (size_t) n;

        if (msg.msg_flags & MSG_CTRUNC)
            goto fail;

        for (cmsg = CMSG_FIRSTHDR (&msg); cmsg != NULL;
             cmsg = CMSG_NXTHDR (&msg, cmsg)) {
            if (cmsg->cmsg_level == SOL_SOCKET &&
                cmsg->cmsg_type == SCM_RIGHTS) {
                size_t data_len = cmsg->cmsg_len - CMSG_LEN (0);
                int nfds = (int) (data_len / sizeof (int));
                int j;
                for (j = 0; j < nfds; j++) {
                    int rfd;
                    memcpy (&rfd, CMSG_DATA (cmsg) + (size_t) j * sizeof (int),
                            sizeof (int));
                    if (fd_count < 3) {
                        fds[fd_count++] = rfd;
                    } else {
                        close (rfd);
                        goto fail;
                    }
                }
            }
        }
    }

    *fd_count_out = fd_count;
    return 0;

fail:
    for (i = 0; i < 3; i++) {
        if (fds[i] >= 0) {
            close (fds[i]);
            fds[i] = -1;
        }
    }
    *fd_count_out = 0;
    return -1;
}

static int
check_immutable_env (char *const *req_env, int req_envc)
{
    size_t i;
    for (i = 0; i < g_env_snapshot_count; i++) {
        const struct env_snapshot_entry *e = &g_env_snapshot[i];
        const char *found = NULL;
        int j;

        for (j = 0; j < req_envc; j++) {
            const char *entry = req_env[j];
            if (strncmp (entry, e->key, e->key_len) == 0 &&
                entry[e->key_len] == '=') {
                found = entry + e->key_len + 1;
                break;
            }
        }

        if (e->present) {
            if (!found || strcmp (found, e->value) != 0)
                return 0;
        } else {
            if (found != NULL)
                return 0;
        }
    }
    return 1;
}

static int
bind_listen_socket (const char *sock_path, struct stat *bound_st,
                    char **tmp_used_out)
{
    struct sockaddr_un addr;
    size_t path_len;
    int fd;
    char tmp_path[sizeof (addr.sun_path)];
    int use_tmp = 0;

    *tmp_used_out = NULL;
    path_len = strlen (sock_path);
    if (path_len == 0 || path_len >= sizeof (addr.sun_path)) {
        fprintf (stderr, "bangtex zygote: socket path too long: %s\n", sock_path);
        return -1;
    }

    fd = socket (AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) {
        fprintf (stderr, "bangtex zygote: socket() failed: %s\n", strerror (errno));
        return -1;
    }

    if (path_len + 24 < sizeof (addr.sun_path)) {
        int n = snprintf (tmp_path, sizeof (tmp_path), "%s.%ld.tmp",
                          sock_path, (long) getpid ());
        if (n > 0 && (size_t) n < sizeof (addr.sun_path))
            use_tmp = 1;
    }

    memset (&addr, 0, sizeof (addr));
    addr.sun_family = AF_UNIX;

    if (use_tmp) {
        mode_t old_umask;
        (void) unlink (tmp_path);
        memcpy (addr.sun_path, tmp_path, strlen (tmp_path) + 1);
        old_umask = umask (0077);
        if (bind (fd, (struct sockaddr *) &addr, sizeof (addr)) != 0) {
            int saved = errno;
            umask (old_umask);
            close (fd);
            fprintf (stderr, "bangtex zygote: bind(%s) failed: %s\n",
                     tmp_path, strerror (saved));
            return -1;
        }
        umask (old_umask);
        (void) chmod (tmp_path, 0600);
        if (listen (fd, 64) != 0) {
            int saved = errno;
            (void) unlink (tmp_path);
            close (fd);
            fprintf (stderr, "bangtex zygote: listen() failed: %s\n", strerror (saved));
            return -1;
        }
        if (rename (tmp_path, sock_path) != 0) {
            int saved = errno;
            (void) unlink (tmp_path);
            close (fd);
            fprintf (stderr, "bangtex zygote: rename(%s -> %s) failed: %s\n",
                     tmp_path, sock_path, strerror (saved));
            return -1;
        }
    } else {
        mode_t old_umask;
        (void) unlink (sock_path);
        memcpy (addr.sun_path, sock_path, path_len + 1);
        old_umask = umask (0077);
        if (bind (fd, (struct sockaddr *) &addr, sizeof (addr)) != 0) {
            int saved = errno;
            umask (old_umask);
            close (fd);
            fprintf (stderr, "bangtex zygote: bind(%s) failed: %s\n",
                     sock_path, strerror (saved));
            return -1;
        }
        umask (old_umask);
        (void) chmod (sock_path, 0600);
        if (listen (fd, 64) != 0) {
            int saved = errno;
            (void) unlink (sock_path);
            close (fd);
            fprintf (stderr, "bangtex zygote: listen() failed: %s\n", strerror (saved));
            return -1;
        }
    }

    if (lstat (sock_path, bound_st) != 0) {
        memset (bound_st, 0, sizeof (*bound_st));
    }
    return fd;
}

static void
unlink_if_same_socket (const char *sock_path, const struct stat *bound_st)
{
    struct stat cur;
    if (!sock_path || bound_st->st_ino == 0)
        return;
    if (lstat (sock_path, &cur) == 0 &&
        cur.st_dev == bound_st->st_dev &&
        cur.st_ino == bound_st->st_ino) {
        (void) unlink (sock_path);
    }
}

static void
notify_ready_fd (void)
{
    if (g_ready_fd >= 0) {
        char buf[64];
        int n = snprintf (buf, sizeof (buf), "READY %ld\n", (long) getpid ());
        if (n > 0) {
            size_t written = 0;
            while (written < (size_t) n) {
                ssize_t r = write (g_ready_fd, buf + written, (size_t) n - written);
                if (r < 0) {
                    if (errno == EINTR)
                        continue;
                    break;
                }
                if (r == 0)
                    break;
                written += (size_t) r;
            }
        }
        close (g_ready_fd);
        g_ready_fd = -1;
    }
}

/* Public configuration & state API. */

int
bangtex_zygote_warmup_p (void)
{
    return g_warmup_active;
}

int
bangtex_zygote_child_p (void)
{
    return g_child_active;
}

void
bangtex_zygote_set_serve_socket (const char *path)
{
    free (g_serve_socket);
    if (path && *path) {
        g_serve_socket = strdup (path);
        g_warmup_active = 1;
    } else {
        g_serve_socket = NULL;
        g_warmup_active = 0;
    }
}

const char *
bangtex_zygote_get_serve_socket (void)
{
    return g_serve_socket;
}

void
bangtex_zygote_set_ready_fd (int fd)
{
    g_ready_fd = fd;
}

void
bangtex_zygote_set_idle_timeout (int seconds)
{
    g_idle_timeout = seconds > 0 ? seconds : 0;
}

void
bangtex_zygote_set_max_jobs (int max_jobs)
{
    if (max_jobs < 1)
        max_jobs = 1;
    if (max_jobs > ZYGOTE_LIMIT_MAX_JOBS)
        max_jobs = ZYGOTE_LIMIT_MAX_JOBS;
    g_max_jobs = max_jobs;
}

void
bangtex_zygote_set_no_font_prewarm (int flag)
{
    g_no_font_prewarm = flag ? 1 : 0;
}

void
bangtex_zygote_snapshot_startup_env (void)
{
    size_t count = 0;
    size_t i;

    if (g_env_snapshot != NULL)
        return;

    while (immutable_env_keys[count] != NULL)
        count++;

    g_env_snapshot = (struct env_snapshot_entry *)
        calloc (count, sizeof (struct env_snapshot_entry));
    if (!g_env_snapshot)
        return;
    g_env_snapshot_count = count;

    for (i = 0; i < count; i++) {
        const char *k = immutable_env_keys[i];
        const char *v = getenv (k);
        g_env_snapshot[i].key = k;
        g_env_snapshot[i].key_len = strlen (k);
        if (v != NULL) {
            g_env_snapshot[i].present = 1;
            g_env_snapshot[i].value = strdup (v);
        } else {
            g_env_snapshot[i].present = 0;
            g_env_snapshot[i].value = NULL;
        }
    }
}

void
bangtex_zygote_record_loaded_fmt (const char *path, int fd)
{
    struct stat st;
    (void) path;
    if (fd >= 0 && fstat (fd, &st) == 0) {
        g_loaded_fmt_valid = 1;
        g_loaded_fmt_dev = st.st_dev;
        g_loaded_fmt_ino = st.st_ino;
        g_loaded_fmt_size = st.st_size;
        g_loaded_fmt_mtime = st.st_mtim.tv_sec;
        g_loaded_fmt_mtime_nsec = st.st_mtim.tv_nsec;
    }
}

int
bangtex_zygote_verify_loaded_fmt (const char *resolved_path)
{
    struct stat st;
    if (!g_loaded_fmt_valid || !resolved_path || !*resolved_path)
        return 0;
    if (stat (resolved_path, &st) != 0)
        return 0;
    return st.st_dev == g_loaded_fmt_dev
        && st.st_ino == g_loaded_fmt_ino
        && st.st_size == g_loaded_fmt_size
        && st.st_mtim.tv_sec == g_loaded_fmt_mtime
        && st.st_mtim.tv_nsec == g_loaded_fmt_mtime_nsec;
}

static void
reap_finished_children (struct worker_slot *slots, int max_slots,
                        int *active_jobs, uint64_t *last_active_ms)
{
    for (;;) {
        int wstatus = 0;
        pid_t pid = waitpid (-1, &wstatus, WNOHANG);
        int i;

        if (pid <= 0)
            break;

        for (i = 0; i < max_slots; i++) {
            if (slots[i].pid == pid) {
                if (slots[i].reject_fd >= 0) {
                    unsigned char rbuf[4];
                    ssize_t rn = read (slots[i].reject_fd, rbuf, sizeof (rbuf));
                    close (slots[i].reject_fd);
                    slots[i].reject_fd = -1;
                    if (rn == 4 && slots[i].client_fd >= 0) {
                        uint32_t reason = read_le32 (rbuf);
                        (void) send_response (slots[i].client_fd,
                                              BANGTEX_ZYGOTE_RESP_REJECT, reason);
                        close (slots[i].client_fd);
                        slots[i].client_fd = -1;
                    }
                }
                if (slots[i].client_fd >= 0) {
                    if (WIFEXITED (wstatus)) {
                        (void) send_response (slots[i].client_fd,
                                              BANGTEX_ZYGOTE_RESP_EXITED,
                                              (uint32_t) WEXITSTATUS (wstatus));
                    } else if (WIFSIGNALED (wstatus)) {
                        (void) send_response (slots[i].client_fd,
                                              BANGTEX_ZYGOTE_RESP_SIGNALED,
                                              (uint32_t) WTERMSIG (wstatus));
                    } else {
                        (void) send_response (slots[i].client_fd,
                                              BANGTEX_ZYGOTE_RESP_ERROR, 0U);
                    }
                    close (slots[i].client_fd);
                    slots[i].client_fd = -1;
                }
                slots[i].pid = -1;
                slots[i].canceled = 0;
                (*active_jobs)--;
                *last_active_ms = monotonic_ms ();
                break;
            }
        }
    }
}

/* Park the single-threaded warmed-up Zygote process after load_fmt_file().
   Returns 1 in a forked child ready to execute a document;
   returns 0 in the parent on fatal startup error (exits 0 directly on clean shutdown). */
int
bangtex_zygote_park (int dumped_interaction)
{
    struct stat bound_st;
    char *tmp_used = NULL;
    int listen_fd = -1;
    struct worker_slot *slots = NULL;
    struct pollfd *pfds = NULL;
    int *pfd_slot = NULL;
    int *pfd_kind = NULL;
    int max_slots = g_max_jobs;
    int active_jobs = 0;
    int shutdown_requested = 0;
    uint64_t last_active_ms;
    int i;

    if (!g_serve_socket || !*g_serve_socket)
        return 0;

    ensure_stdio_open ();
    snapshot_kpse_self_env ();

    if (!g_no_font_prewarm)
        bangtex_prewarm_font_manager ();

    fflush (stdout);
    fflush (stderr);

    if (install_server_signals () != 0) {
        fprintf (stderr, "bangtex zygote: failed to install signals: %s\n",
                 strerror (errno));
        return 0;
    }

    listen_fd = bind_listen_socket (g_serve_socket, &bound_st, &tmp_used);
    if (listen_fd < 0)
        return 0;

    slots = (struct worker_slot *) malloc ((size_t) max_slots * sizeof (*slots));
    pfds = (struct pollfd *) malloc ((size_t) (2 + max_slots * 2) * sizeof (*pfds));
    pfd_slot = (int *) malloc ((size_t) (2 + max_slots * 2) * sizeof (*pfd_slot));
    pfd_kind = (int *) malloc ((size_t) (2 + max_slots * 2) * sizeof (*pfd_kind));
    if (!slots || !pfds || !pfd_slot || !pfd_kind) {
        close (listen_fd);
        unlink_if_same_socket (g_serve_socket, &bound_st);
        free (slots);
        free (pfds);
        free (pfd_slot);
        free (pfd_kind);
        return 0;
    }

    for (i = 0; i < max_slots; i++) {
        slots[i].pid = -1;
        slots[i].client_fd = -1;
        slots[i].reject_fd = -1;
        slots[i].canceled = 0;
    }

    notify_ready_fd ();
    last_active_ms = monotonic_ms ();

    for (;;) {
        nfds_t nfds = 0;
        int timeout_ms = -1;
        int ready;

        reap_finished_children (slots, max_slots, &active_jobs, &last_active_ms);

        if (g_stop_requested) {
            shutdown_requested = 1;
            break;
        }
        if (shutdown_requested && active_jobs == 0)
            break;

        if (g_idle_timeout > 0 && active_jobs == 0) {
            uint64_t now = monotonic_ms ();
            uint64_t deadline = last_active_ms + (uint64_t) g_idle_timeout * 1000ULL;
            if (now >= deadline) {
                shutdown_requested = 1;
                break;
            }
            if (deadline - now > (uint64_t) INT_MAX)
                timeout_ms = INT_MAX;
            else
                timeout_ms = (int) (deadline - now);
        }

        pfds[nfds].fd = g_sig_pipe[0];
        pfds[nfds].events = POLLIN;
        pfds[nfds].revents = 0;
        pfd_slot[nfds] = -1;
        pfd_kind[nfds] = 0;
        nfds++;

        if (!shutdown_requested && active_jobs < max_slots) {
            pfds[nfds].fd = listen_fd;
            pfds[nfds].events = POLLIN;
            pfds[nfds].revents = 0;
            pfd_slot[nfds] = -1;
            pfd_kind[nfds] = 1;
            nfds++;
        }

        for (i = 0; i < max_slots; i++) {
            if (slots[i].pid <= 0)
                continue;
            if (slots[i].reject_fd >= 0) {
                pfds[nfds].fd = slots[i].reject_fd;
                pfds[nfds].events = POLLIN | POLLHUP;
                pfds[nfds].revents = 0;
                pfd_slot[nfds] = i;
                pfd_kind[nfds] = 2;
                nfds++;
            }
            if (slots[i].client_fd >= 0) {
                pfds[nfds].fd = slots[i].client_fd;
                pfds[nfds].events = POLLIN | POLLHUP | POLLERR;
                pfds[nfds].revents = 0;
                pfd_slot[nfds] = i;
                pfd_kind[nfds] = 3;
                nfds++;
            }
        }

        ready = poll (pfds, nfds, timeout_ms);
        if (ready < 0) {
            if (errno == EINTR)
                continue;
            break;
        }
        if (ready == 0)
            continue;

        for (i = 0; i < (int) nfds; i++) {
            short rev = pfds[i].revents;
            int kind = pfd_kind[i];
            int slot_idx = pfd_slot[i];

            if (!rev)
                continue;

            if (kind == 0) {
                drain_sig_pipe ();
                reap_finished_children (slots, max_slots, &active_jobs, &last_active_ms);
            } else if (kind == 2 && slot_idx >= 0) {
                unsigned char rbuf[4];
                ssize_t rn = read (slots[slot_idx].reject_fd, rbuf, sizeof (rbuf));
                if (rn == 4) {
                    uint32_t reason = read_le32 (rbuf);
                    if (slots[slot_idx].client_fd >= 0) {
                        (void) send_response (slots[slot_idx].client_fd,
                                              BANGTEX_ZYGOTE_RESP_REJECT, reason);
                        close (slots[slot_idx].client_fd);
                        slots[slot_idx].client_fd = -1;
                    }
                    close (slots[slot_idx].reject_fd);
                    slots[slot_idx].reject_fd = -1;
                } else if (rn == 0 || (rn < 0 && errno != EAGAIN && errno != EINTR)) {
                    /* Child accepted the job (closed reject_pipe write end). */
                    close (slots[slot_idx].reject_fd);
                    slots[slot_idx].reject_fd = -1;
                }
            } else if (kind == 3 && slot_idx >= 0) {
                if (slots[slot_idx].client_fd >= 0 && !slots[slot_idx].canceled) {
                    char peek_ch;
                    ssize_t pr = recv (slots[slot_idx].client_fd, &peek_ch, 1,
                                       MSG_PEEK | MSG_DONTWAIT);
                    if (pr == 0 || (pr < 0 && errno != EAGAIN && errno != EWOULDBLOCK &&
                                    errno != EINTR)) {
                        /* Client disconnected early: cancel worker process group. */
                        slots[slot_idx].canceled = 1;
                        if (slots[slot_idx].pid > 0)
                            (void) kill (-slots[slot_idx].pid, SIGTERM);
                        close (slots[slot_idx].client_fd);
                        slots[slot_idx].client_fd = -1;
                    }
                }
            } else if (kind == 1) {
                int cfd = accept4 (listen_fd, NULL, NULL, SOCK_CLOEXEC);
                unsigned char hdr[ZYGOTE_HEADER_BYTES];
                int stdio_fds[3] = { -1, -1, -1 };
                int fd_count = 0;
                uint32_t version;
                uint32_t cmd;
                uint32_t payload_len;
                unsigned char *payload = NULL;
                struct zygote_request req;
                int reject_pipe[2] = { -1, -1 };
                int free_idx = -1;
                pid_t child_pid;
                int k;

                if (cfd < 0)
                    continue;

                set_sock_timeout (cfd, ZYGOTE_RECV_TIMEOUT_SEC);

                if (recv_header_and_fds (cfd, hdr, stdio_fds, &fd_count) != 0) {
                    close (cfd);
                    continue;
                }

                if (memcmp (hdr, BANGTEX_ZYGOTE_MAGIC, 4) != 0) {
                    for (k = 0; k < 3; k++)
                        if (stdio_fds[k] >= 0) close (stdio_fds[k]);
                    (void) send_response (cfd, BANGTEX_ZYGOTE_RESP_REJECT,
                                          BANGTEX_ZYGOTE_REJECT_PROTOCOL);
                    close (cfd);
                    continue;
                }

                version = read_le32 (hdr + 4);
                cmd = read_le32 (hdr + 8);
                payload_len = read_le32 (hdr + 12);

                if (version != BANGTEX_ZYGOTE_VERSION ||
                    payload_len > ZYGOTE_MAX_PAYLOAD) {
                    for (k = 0; k < 3; k++)
                        if (stdio_fds[k] >= 0) close (stdio_fds[k]);
                    (void) send_response (cfd, BANGTEX_ZYGOTE_RESP_REJECT,
                                          BANGTEX_ZYGOTE_REJECT_PROTOCOL);
                    close (cfd);
                    continue;
                }

                if (cmd == BANGTEX_ZYGOTE_CMD_PING) {
                    for (k = 0; k < 3; k++)
                        if (stdio_fds[k] >= 0) close (stdio_fds[k]);
                    (void) send_response (cfd, BANGTEX_ZYGOTE_RESP_PONG,
                                          (uint32_t) getpid ());
                    close (cfd);
                    last_active_ms = monotonic_ms ();
                    continue;
                }

                if (cmd == BANGTEX_ZYGOTE_CMD_SHUTDOWN) {
                    for (k = 0; k < 3; k++)
                        if (stdio_fds[k] >= 0) close (stdio_fds[k]);
                    (void) send_response (cfd, BANGTEX_ZYGOTE_RESP_PONG,
                                          (uint32_t) getpid ());
                    close (cfd);
                    shutdown_requested = 1;
                    break;
                }

                if (cmd != BANGTEX_ZYGOTE_CMD_RUN || fd_count != 3 ||
                    payload_len == 0) {
                    for (k = 0; k < 3; k++)
                        if (stdio_fds[k] >= 0) close (stdio_fds[k]);
                    (void) send_response (cfd, BANGTEX_ZYGOTE_RESP_REJECT,
                                          BANGTEX_ZYGOTE_REJECT_PROTOCOL);
                    close (cfd);
                    continue;
                }

                payload = (unsigned char *) malloc (payload_len);
                if (!payload || recv_all (cfd, payload, payload_len) != 0) {
                    free (payload);
                    for (k = 0; k < 3; k++)
                        if (stdio_fds[k] >= 0) close (stdio_fds[k]);
                    close (cfd);
                    continue;
                }

                memset (&req, 0, sizeof (req));
                if (parse_run_payload (payload, payload_len, &req) != 0) {
                    free (payload);
                    for (k = 0; k < 3; k++)
                        if (stdio_fds[k] >= 0) close (stdio_fds[k]);
                    (void) send_response (cfd, BANGTEX_ZYGOTE_RESP_REJECT,
                                          BANGTEX_ZYGOTE_REJECT_PROTOCOL);
                    close (cfd);
                    continue;
                }
                free (payload);
                payload = NULL;

                if (!check_immutable_env (req.env, req.envc)) {
                    free_request (&req);
                    for (k = 0; k < 3; k++)
                        close (stdio_fds[k]);
                    (void) send_response (cfd, BANGTEX_ZYGOTE_RESP_REJECT,
                                          BANGTEX_ZYGOTE_REJECT_ENV);
                    close (cfd);
                    continue;
                }

                for (k = 0; k < max_slots; k++) {
                    if (slots[k].pid <= 0) {
                        free_idx = k;
                        break;
                    }
                }
                if (free_idx < 0) {
                    free_request (&req);
                    for (k = 0; k < 3; k++)
                        close (stdio_fds[k]);
                    (void) send_response (cfd, BANGTEX_ZYGOTE_RESP_ERROR, EAGAIN);
                    close (cfd);
                    continue;
                }

                if (pipe2 (reject_pipe, O_CLOEXEC) != 0) {
                    int err = errno;
                    free_request (&req);
                    for (k = 0; k < 3; k++)
                        close (stdio_fds[k]);
                    (void) send_response (cfd, BANGTEX_ZYGOTE_RESP_ERROR, (uint32_t) err);
                    close (cfd);
                    continue;
                }

                /* Clear socket timeouts before handing off to active tracking. */
                set_sock_timeout (cfd, 0);

                fflush (stdout);
                fflush (stderr);

                child_pid = fork ();
                if (child_pid < 0) {
                    int err = errno;
                    close (reject_pipe[0]);
                    close (reject_pipe[1]);
                    free_request (&req);
                    for (k = 0; k < 3; k++)
                        close (stdio_fds[k]);
                    (void) send_response (cfd, BANGTEX_ZYGOTE_RESP_ERROR, (uint32_t) err);
                    close (cfd);
                    continue;
                }

                if (child_pid == 0) {
                    /* --- FORKED WORKER CHILD --- */
                    unsigned int reject_reason = 0;
                    int e_idx;

                    /* Place child in its own process group so parent cancellation
                       also terminates xdvipdfmx or any child sub-processes. */
                    (void) setpgid (0, 0);

                    restore_child_signals ();
                    close (listen_fd);
                    close (cfd);
                    close (reject_pipe[0]);
                    close (g_sig_pipe[0]);
                    close (g_sig_pipe[1]);
                    for (k = 0; k < max_slots; k++) {
                        if (slots[k].client_fd >= 0)
                            close (slots[k].client_fd);
                        if (slots[k].reject_fd >= 0)
                            close (slots[k].reject_fd);
                    }
                    free (slots);
                    free (pfds);
                    free (pfd_slot);
                    free (pfd_kind);

                    if (req.umask_val != 0xffffffffU)
                        (void) umask ((mode_t) (req.umask_val & 0777U));

                    if (chdir (req.cwd) != 0) {
                        unsigned char rb[4];
                        ssize_t ignored;
                        write_le32 (rb, BANGTEX_ZYGOTE_REJECT_CWD);
                        ignored = write (reject_pipe[1], rb, 4);
                        (void) ignored;
                        _exit (0);
                    }

                    /* Replace process environment with caller's exact environment,
                       then restore Kpathsea/Web2C startup self-directory vars. */
                    (void) clearenv ();
                    for (e_idx = 0; e_idx < req.envc; e_idx++) {
                        (void) putenv (req.env[e_idx]);
                    }
                    restore_kpse_self_env ();
                    tzset ();

                    if (!bangtex_zygote_child_validate (req.argc, req.argv,
                                                        &reject_reason)) {
                        unsigned char rb[4];
                        ssize_t ignored;
                        write_le32 (rb, reject_reason ? reject_reason
                                                      : BANGTEX_ZYGOTE_REJECT_OPTION);
                        ignored = write (reject_pipe[1], rb, 4);
                        (void) ignored;
                        _exit (0);
                    }

                    /* Accepted! Close reject_pipe[1] (signals acceptance to parent)
                       and switch stdio to caller's descriptors. */
                    close (reject_pipe[1]);
                    if (install_child_stdio (stdio_fds) != 0)
                        _exit (1);

                    bangtex_zygote_child_commit (req.argc, req.argv,
                                                 dumped_interaction);

                    g_warmup_active = 0;
                    g_child_active = 1;
                    /* Return to WEB main_body() -> goto start_of_TEX. */
                    return 1;
                }

                /* --- ZYGOTE PARENT --- */
                (void) setpgid (child_pid, child_pid);
                close (reject_pipe[1]);
                (void) fcntl (reject_pipe[0], F_SETFL, O_NONBLOCK);
                for (k = 0; k < 3; k++)
                    close (stdio_fds[k]);
                free_request (&req);

                slots[free_idx].pid = child_pid;
                slots[free_idx].client_fd = cfd;
                slots[free_idx].reject_fd = reject_pipe[0];
                slots[free_idx].canceled = 0;
                active_jobs++;
                last_active_ms = monotonic_ms ();
            }
        }
    }

    /* Clean server shutdown. */
    close (listen_fd);
    unlink_if_same_socket (g_serve_socket, &bound_st);

    if (g_stop_requested && active_jobs > 0) {
        for (i = 0; i < max_slots; i++) {
            if (slots[i].pid > 0)
                (void) kill (-slots[i].pid, SIGTERM);
        }
    }

    /* Reap any remaining children cleanly before exiting. */
    while (active_jobs > 0) {
        int wstatus = 0;
        pid_t pid = waitpid (-1, &wstatus, 0);
        if (pid < 0) {
            if (errno == EINTR)
                continue;
            break;
        }
        for (i = 0; i < max_slots; i++) {
            if (slots[i].pid == pid) {
                if (slots[i].reject_fd >= 0)
                    close (slots[i].reject_fd);
                if (slots[i].client_fd >= 0) {
                    if (WIFEXITED (wstatus))
                        (void) send_response (slots[i].client_fd,
                                              BANGTEX_ZYGOTE_RESP_EXITED,
                                              (uint32_t) WEXITSTATUS (wstatus));
                    else if (WIFSIGNALED (wstatus))
                        (void) send_response (slots[i].client_fd,
                                              BANGTEX_ZYGOTE_RESP_SIGNALED,
                                              (uint32_t) WTERMSIG (wstatus));
                    close (slots[i].client_fd);
                }
                slots[i].pid = -1;
                active_jobs--;
                break;
            }
        }
    }

    close (g_sig_pipe[0]);
    close (g_sig_pipe[1]);
    free (slots);
    free (pfds);
    free (pfd_slot);
    free (pfd_kind);

    /* Normal graceful exit from Zygote server. */
    _exit (0);
}

/* --- Native C Client (fast path before maininit()) --- */

static int
opt_eq (const char *arg, const char *name)
{
    if (arg[0] != '-')
        return 0;
    arg++;
    if (arg[0] == '-')
        arg++;
    return strcmp (arg, name) == 0;
}

static const char *
opt_prefix_val (const char *arg, const char *name)
{
    size_t n = strlen (name);
    if (arg[0] != '-')
        return NULL;
    arg++;
    if (arg[0] == '-')
        arg++;
    if (strncmp (arg, name, n) == 0 && arg[n] == '=')
        return arg + n + 1;
    return NULL;
}

static int
client_run_over_socket (const char *sock_path, int argc, char **argv,
                        uint32_t *resp_kind_out, uint32_t *resp_code_out)
{
    struct sockaddr_un addr;
    size_t path_len;
    int fd;
    char cwd_buf[PATH_MAX];
    size_t cwd_len;
    int envc = 0;
    size_t payload_len;
    unsigned char *payload;
    unsigned char hdr[ZYGOTE_HEADER_BYTES];
    struct msghdr msg;
    struct iovec iov;
    union {
        char buf[CMSG_SPACE (sizeof (int) * 3)];
        struct cmsghdr align;
    } ctrl;
    struct cmsghdr *cmsg;
    int stdio_fds[3] = { 0, 1, 2 };
    size_t pos;
    mode_t cur_umask;
    int i;
    unsigned char resp[ZYGOTE_RESP_BYTES];

    *resp_kind_out = 0;
    *resp_code_out = 0;

    path_len = strlen (sock_path);
    if (path_len == 0 || path_len >= sizeof (addr.sun_path))
        return -1;

    if (!getcwd (cwd_buf, sizeof (cwd_buf)))
        return -1;
    cwd_len = strlen (cwd_buf);

    if (environ) {
        while (environ[envc] != NULL)
            envc++;
    }

    payload_len = 4 + 4 + cwd_len + 4 + 4;
    for (i = 0; i < argc; i++)
        payload_len += 4 + strlen (argv[i]);
    for (i = 0; i < envc; i++)
        payload_len += 4 + strlen (environ[i]);

    if (payload_len > ZYGOTE_MAX_PAYLOAD)
        return -1;

    fd = socket (AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return -1;

    memset (&addr, 0, sizeof (addr));
    addr.sun_family = AF_UNIX;
    memcpy (addr.sun_path, sock_path, path_len + 1);

    if (connect (fd, (struct sockaddr *) &addr, sizeof (addr)) != 0) {
        close (fd);
        return -1;
    }

    payload = (unsigned char *) malloc (payload_len);
    if (!payload) {
        close (fd);
        return -1;
    }

    cur_umask = umask (0);
    (void) umask (cur_umask);

    pos = 0;
    write_le32 (payload + pos, (uint32_t) (cur_umask & 0777U));
    pos += 4;
    write_le32 (payload + pos, (uint32_t) cwd_len);
    pos += 4;
    memcpy (payload + pos, cwd_buf, cwd_len);
    pos += cwd_len;

    write_le32 (payload + pos, (uint32_t) argc);
    pos += 4;
    for (i = 0; i < argc; i++) {
        size_t n = strlen (argv[i]);
        write_le32 (payload + pos, (uint32_t) n);
        pos += 4;
        memcpy (payload + pos, argv[i], n);
        pos += n;
    }

    write_le32 (payload + pos, (uint32_t) envc);
    pos += 4;
    for (i = 0; i < envc; i++) {
        size_t n = strlen (environ[i]);
        write_le32 (payload + pos, (uint32_t) n);
        pos += 4;
        memcpy (payload + pos, environ[i], n);
        pos += n;
    }

    memcpy (hdr, BANGTEX_ZYGOTE_MAGIC, 4);
    write_le32 (hdr + 4, BANGTEX_ZYGOTE_VERSION);
    write_le32 (hdr + 8, BANGTEX_ZYGOTE_CMD_RUN);
    write_le32 (hdr + 12, (uint32_t) payload_len);

    memset (&msg, 0, sizeof (msg));
    memset (&ctrl, 0, sizeof (ctrl));
    iov.iov_base = hdr;
    iov.iov_len = sizeof (hdr);
    msg.msg_iov = &iov;
    msg.msg_iovlen = 1;
    msg.msg_control = ctrl.buf;
    msg.msg_controllen = CMSG_SPACE (sizeof (stdio_fds));

    cmsg = CMSG_FIRSTHDR (&msg);
    cmsg->cmsg_level = SOL_SOCKET;
    cmsg->cmsg_type = SCM_RIGHTS;
    cmsg->cmsg_len = CMSG_LEN (sizeof (stdio_fds));
    memcpy (CMSG_DATA (cmsg), stdio_fds, sizeof (stdio_fds));

    /* Send header + SCM_RIGHTS FDs atomically (retry only on EINTR). */
    for (;;) {
        ssize_t sent = sendmsg (fd, &msg, MSG_NOSIGNAL);
        if (sent < 0) {
            if (errno == EINTR)
                continue;
            free (payload);
            close (fd);
            return -1;
        }
        if ((size_t) sent < sizeof (hdr)) {
            if (send_all (fd, hdr + sent, sizeof (hdr) - (size_t) sent) != 0) {
                free (payload);
                close (fd);
                return -1;
            }
        }
        break;
    }

    if (send_all (fd, payload, payload_len) != 0) {
        free (payload);
        close (fd);
        return -1;
    }
    free (payload);

    if (recv_all (fd, resp, sizeof (resp)) != 0 ||
        memcmp (resp, BANGTEX_ZYGOTE_RESP_MAGIC, 4) != 0) {
        close (fd);
        return -1;
    }

    *resp_kind_out = read_le32 (resp + 4);
    *resp_code_out = read_le32 (resp + 8);
    close (fd);
    return 0;
}

void
bangtex_zygote_maybe_client (int *argc_p, char ***argv_p)
{
    int ac = *argc_p;
    char **av = *argv_p;
    const char *sock_path = getenv ("BANGTEX_ZYGOTE_SOCKET");
    const char *req_env = getenv ("BANGTEX_ZYGOTE_REQUIRE");
    int require_zygote = (req_env && strcmp (req_env, "1") == 0);
    int bypass = 0;
    int stripped_any = 0;
    char **clean_argv;
    int clean_argc = 0;
    int i;
    int parsing_opts = 1;
    uint32_t resp_kind = 0;
    uint32_t resp_code = 0;

    if (sock_path && !*sock_path)
        sock_path = NULL;

    clean_argv = (char **) malloc (((size_t) ac + 1) * sizeof (char *));
    if (!clean_argv)
        return;

    clean_argv[clean_argc++] = av[0];

    for (i = 1; i < ac; i++) {
        const char *arg = av[i];
        const char *val;

        if (!parsing_opts) {
            clean_argv[clean_argc++] = av[i];
            continue;
        }
        if (strcmp (arg, "--") == 0) {
            parsing_opts = 0;
            clean_argv[clean_argc++] = av[i];
            continue;
        }
        if (arg[0] != '-') {
            parsing_opts = 0;
            clean_argv[clean_argc++] = av[i];
            continue;
        }

        val = opt_prefix_val (arg, "zygote-socket");
        if (val != NULL) {
            sock_path = *val ? val : NULL;
            stripped_any = 1;
            continue;
        }
        if (opt_eq (arg, "zygote-socket") && i + 1 < ac) {
            sock_path = av[++i];
            stripped_any = 1;
            continue;
        }
        if (opt_eq (arg, "zygote-require")) {
            require_zygote = 1;
            stripped_any = 1;
            continue;
        }

        if (opt_eq (arg, "ini") || opt_eq (arg, "help") ||
            opt_eq (arg, "version") || opt_eq (arg, "zygote-serve") ||
            opt_prefix_val (arg, "zygote-serve") != NULL) {
            bypass = 1;
        }

        /* Skip option value for standard options that take a separate argument
           so a filename-like value does not end option scanning prematurely. */
        if (opt_eq (arg, "fmt") || opt_eq (arg, "efmt") ||
            opt_eq (arg, "progname") || opt_eq (arg, "jobname") ||
            opt_eq (arg, "output-directory") || opt_eq (arg, "output-driver") ||
            opt_eq (arg, "papersize") || opt_eq (arg, "interaction") ||
            opt_eq (arg, "synctex") || opt_eq (arg, "output-comment") ||
            opt_eq (arg, "kpathsea-debug") || opt_eq (arg, "translate-file") ||
            opt_eq (arg, "default-translate-file") || opt_eq (arg, "mktex") ||
            opt_eq (arg, "no-mktex") || opt_eq (arg, "zygote-ready-fd") ||
            opt_eq (arg, "zygote-idle-timeout") || opt_eq (arg, "zygote-max-jobs")) {
            clean_argv[clean_argc++] = av[i];
            if (i + 1 < ac)
                clean_argv[clean_argc++] = av[++i];
            continue;
        }

        clean_argv[clean_argc++] = av[i];
    }
    clean_argv[clean_argc] = NULL;

    if (!sock_path || bypass) {
        if (stripped_any) {
            *argc_p = clean_argc;
            *argv_p = clean_argv;
        } else {
            free (clean_argv);
        }
        return;
    }

    if (client_run_over_socket (sock_path, clean_argc, clean_argv,
                                &resp_kind, &resp_code) == 0) {
        if (resp_kind == BANGTEX_ZYGOTE_RESP_EXITED)
            _exit ((int) resp_code);
        if (resp_kind == BANGTEX_ZYGOTE_RESP_SIGNALED)
            _exit (128 + (int) resp_code);
        if (require_zygote) {
            fprintf (stderr,
                     "bangtex: zygote at %s did not execute job (kind=%u code=%u)\n",
                     sock_path, (unsigned) resp_kind, (unsigned) resp_code);
            _exit (1);
        }
    } else if (require_zygote) {
        fprintf (stderr, "bangtex: failed to connect to zygote at %s\n", sock_path);
        _exit (1);
    }

    /* Transparent fallback to normal cold execution in this process. */
    *argc_p = clean_argc;
    *argv_p = clean_argv;
}

#else /* !BANGTEX_HAVE_ZYGOTE */

int bangtex_zygote_warmup_p (void) { return 0; }
int bangtex_zygote_child_p (void) { return 0; }
int bangtex_zygote_park (int dumped_interaction) { (void) dumped_interaction; return 0; }
void bangtex_zygote_maybe_client (int *argc_p, char ***argv_p) { (void) argc_p; (void) argv_p; }
void bangtex_zygote_set_serve_socket (const char *path) { (void) path; }
const char *bangtex_zygote_get_serve_socket (void) { return NULL; }
void bangtex_zygote_set_ready_fd (int fd) { (void) fd; }
void bangtex_zygote_set_idle_timeout (int seconds) { (void) seconds; }
void bangtex_zygote_set_max_jobs (int max_jobs) { (void) max_jobs; }
void bangtex_zygote_set_no_font_prewarm (int flag) { (void) flag; }
void bangtex_zygote_snapshot_startup_env (void) {}
void bangtex_zygote_record_loaded_fmt (const char *path, int fd) { (void) path; (void) fd; }
int bangtex_zygote_verify_loaded_fmt (const char *resolved_path) { (void) resolved_path; return 0; }

#endif /* BANGTEX_HAVE_ZYGOTE */

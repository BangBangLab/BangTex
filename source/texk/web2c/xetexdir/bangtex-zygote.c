/* BangTex persistent fork() CoW Zygote server.
   Single-threaded before every fork(); communicates over a private 0600
   AF_UNIX SOCK_STREAM socket using SCM_RIGHTS to forward stdio descriptors. */

#if defined(__linux__) && !defined(WIN32)
#define _GNU_SOURCE
#endif

#include "bangtex-zygote-protocol.h"
#include "bangtex-zygote-state.h"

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

#define ZYGOTE_DEFAULT_MAX_JOBS  16
#define ZYGOTE_LIMIT_MAX_JOBS    128
#define ZYGOTE_RECV_TIMEOUT_SEC  5

struct worker_slot {
    pid_t pid;
    int client_fd;
    int reject_fd;
};

struct zygote_server {
    int listen_fd;
    int active_jobs;
    int stopping;
    uint64_t last_active_ms;
    struct worker_slot slots[ZYGOTE_LIMIT_MAX_JOBS];
};

static char *g_serve_socket = NULL;
static int g_ready_fd = -1;
static int g_idle_timeout = 0;
static int g_max_jobs = ZYGOTE_DEFAULT_MAX_JOBS;
static int g_no_font_prewarm = 0;

static int g_warmup_active = 0;
static int g_child_active = 0;

static int g_sig_pipe[2] = { -1, -1 };
static volatile sig_atomic_t g_stop_requested = 0;

static uint64_t
monotonic_ms (void)
{
    struct timespec ts;
    if (clock_gettime (CLOCK_MONOTONIC, &ts) != 0)
        return 0;
    return (uint64_t) ts.tv_sec * 1000ULL + (uint64_t) (ts.tv_nsec / 1000000L);
}

static void
close_fd (int *fd)
{
    if (*fd >= 0) {
        close (*fd);
        *fd = -1;
    }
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

    if (pipe2 (g_sig_pipe, O_NONBLOCK | O_CLOEXEC) != 0)
        return -1;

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

static int
bind_listen_socket (const char *sock_path, struct stat *bound_st)
{
    struct sockaddr_un addr;
    size_t path_len;
    int fd;
    char tmp_path[sizeof (addr.sun_path)];
    int use_tmp = 0;
    const char *bind_path;
    mode_t old_umask;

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

    bind_path = use_tmp ? tmp_path : sock_path;
    (void) unlink (bind_path);
    memcpy (addr.sun_path, bind_path, strlen (bind_path) + 1);
    old_umask = umask (0077);
    if (bind (fd, (struct sockaddr *) &addr, sizeof (addr)) != 0) {
        int saved = errno;
        umask (old_umask);
        close (fd);
        fprintf (stderr, "bangtex zygote: bind(%s) failed: %s\n",
                 bind_path, strerror (saved));
        return -1;
    }
    umask (old_umask);
    (void) chmod (bind_path, 0600);
    if (listen (fd, 64) != 0) {
        int saved = errno;
        (void) unlink (bind_path);
        close (fd);
        fprintf (stderr, "bangtex zygote: listen() failed: %s\n", strerror (saved));
        return -1;
    }
    if (use_tmp && rename (tmp_path, sock_path) != 0) {
        int saved = errno;
        (void) unlink (tmp_path);
        close (fd);
        fprintf (stderr, "bangtex zygote: rename(%s -> %s) failed: %s\n",
                 tmp_path, sock_path, strerror (saved));
        return -1;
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

/* The child writes a single native integer before exiting on rejection.
   EOF without a reason means the job was accepted. The pipe is private to
   the fork pair and never crosses the socket protocol boundary. */
static void
reject_child (int fd, uint32_t reason)
{
    ssize_t n;
    do {
        n = write (fd, &reason, sizeof (reason));
    } while (n < 0 && errno == EINTR);
    _exit (0);
}

static void
check_rejection (struct worker_slot *slot)
{
    uint32_t reason;
    ssize_t n;
    if (slot->reject_fd < 0)
        return;
    do {
        n = read (slot->reject_fd, &reason, sizeof (reason));
    } while (n < 0 && errno == EINTR);
    if (n < 0 && errno == EAGAIN)
        return;
    close_fd (&slot->reject_fd);
    if (n == sizeof (reason) && slot->client_fd >= 0) {
        zygote_send_response (slot->client_fd, BANGTEX_ZYGOTE_RESP_REJECT, reason);
        close_fd (&slot->client_fd);
    }
}

static void
finish_worker (struct worker_slot *slot, int status)
{
    /* SIGCHLD can arrive before poll reports the rejection pipe. */
    check_rejection (slot);
    close_fd (&slot->reject_fd);
    if (slot->client_fd >= 0) {
        if (WIFEXITED (status))
            zygote_send_response (slot->client_fd, BANGTEX_ZYGOTE_RESP_EXITED,
                                  WEXITSTATUS (status));
        else if (WIFSIGNALED (status))
            zygote_send_response (slot->client_fd, BANGTEX_ZYGOTE_RESP_SIGNALED,
                                  WTERMSIG (status));
        else
            zygote_send_response (slot->client_fd, BANGTEX_ZYGOTE_RESP_ERROR, 0);
        close_fd (&slot->client_fd);
    }
    slot->pid = 0;
}

static void
reap_children (struct zygote_server *server, int options)
{
    while (server->active_jobs > 0) {
        int status;
        pid_t pid = waitpid (-1, &status, options);
        int i;
        if (pid < 0 && errno == EINTR)
            continue;
        if (pid <= 0)
            break;
        for (i = 0; i < g_max_jobs; i++) {
            if (server->slots[i].pid == pid) {
                finish_worker (&server->slots[i], status);
                server->active_jobs--;
                server->last_active_ms = monotonic_ms ();
                break;
            }
        }
    }
}

static void
check_disconnect (struct worker_slot *slot)
{
    char ch;
    ssize_t n;
    if (slot->client_fd < 0)
        return;
    n = recv (slot->client_fd, &ch, 1, MSG_PEEK | MSG_DONTWAIT);
    if (n > 0 || (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)))
        return;
    /* Cancel the entire job, including any running PDF driver. */
    (void) kill (-slot->pid, SIGTERM);
    close_fd (&slot->client_fd);
}

static void
prepare_child (struct zygote_server *server, struct zygote_request *req,
               int reject_fd, int dumped_interaction)
{
    unsigned int reason = 0;
    int i;

    (void) setpgid (0, 0);
    restore_child_signals ();
    close (server->listen_fd);
    close (g_sig_pipe[0]);
    close (g_sig_pipe[1]);
    for (i = 0; i < g_max_jobs; i++) {
        close_fd (&server->slots[i].client_fd);
        close_fd (&server->slots[i].reject_fd);
    }

    if (req->umask_val != 0xffffffffU)
        (void) umask ((mode_t) (req->umask_val & 0777U));
    if (chdir (req->cwd) != 0)
        reject_child (reject_fd, BANGTEX_ZYGOTE_REJECT_CWD);
    zygote_install_child_env (req->env);
    if (!bangtex_zygote_child_validate (req->argc, req->argv, &reason))
        reject_child (reject_fd, reason ? reason : BANGTEX_ZYGOTE_REJECT_OPTION);

    close (reject_fd);
    if (install_child_stdio (req->stdio_fds) != 0)
        _exit (1);
    bangtex_zygote_child_commit (req->argc, req->argv, dumped_interaction);
    g_warmup_active = 0;
    g_child_active = 1;
}

enum job_result { JOB_HANDLED, JOB_TRACKED, JOB_CHILD };

static enum job_result
start_worker (struct zygote_server *server, int client_fd,
              struct zygote_request *req, int dumped_interaction)
{
    struct worker_slot *slot = NULL;
    int reject_pipe[2];
    int i;
    pid_t pid;

    for (i = 0; i < g_max_jobs; i++) {
        if (server->slots[i].pid == 0) {
            slot = &server->slots[i];
            break;
        }
    }
    if (!slot || pipe2 (reject_pipe, O_CLOEXEC) != 0) {
        zygote_send_response (client_fd, BANGTEX_ZYGOTE_RESP_ERROR, slot ? errno : EAGAIN);
        return JOB_HANDLED;
    }

    set_sock_timeout (client_fd, 0);
    fflush (stdout);
    fflush (stderr);
    pid = fork ();
    if (pid < 0) {
        zygote_send_response (client_fd, BANGTEX_ZYGOTE_RESP_ERROR, errno);
        close (reject_pipe[0]);
        close (reject_pipe[1]);
        return JOB_HANDLED;
    }
    if (pid == 0) {
        close (client_fd);
        close (reject_pipe[0]);
        prepare_child (server, req, reject_pipe[1], dumped_interaction);
        return JOB_CHILD;
    }

    (void) setpgid (pid, pid);
    close (reject_pipe[1]);
    (void) fcntl (reject_pipe[0], F_SETFL, O_NONBLOCK);
    slot->pid = pid;
    slot->client_fd = client_fd;
    slot->reject_fd = reject_pipe[0];
    server->active_jobs++;
    server->last_active_ms = monotonic_ms ();
    return JOB_TRACKED;
}

/* The parent releases every request here. Only a tracked worker takes
   ownership of the client socket. Only a child returns to the interpreter. */
static int
accept_request (struct zygote_server *server, int dumped_interaction)
{
    struct zygote_request req;
    enum zygote_read_result status;
    enum job_result job = JOB_HANDLED;
    int fd = accept4 (server->listen_fd, NULL, NULL, SOCK_CLOEXEC);
    if (fd < 0)
        return 0;
    set_sock_timeout (fd, ZYGOTE_RECV_TIMEOUT_SEC);
    status = zygote_receive_request (fd, &req);
    if (status == ZYGOTE_READ_INVALID) {
        zygote_send_response (fd, BANGTEX_ZYGOTE_RESP_REJECT, BANGTEX_ZYGOTE_REJECT_PROTOCOL);
    } else if (status == ZYGOTE_READ_OK) {
        if (req.command == BANGTEX_ZYGOTE_CMD_PING ||
            req.command == BANGTEX_ZYGOTE_CMD_SHUTDOWN) {
            zygote_send_response (fd, BANGTEX_ZYGOTE_RESP_PONG, (uint32_t) getpid ());
            server->last_active_ms = monotonic_ms ();
            server->stopping = req.command == BANGTEX_ZYGOTE_CMD_SHUTDOWN;
        } else if (!zygote_environment_matches (req.env)) {
            zygote_send_response (fd, BANGTEX_ZYGOTE_RESP_REJECT, BANGTEX_ZYGOTE_REJECT_ENV);
        } else {
            job = start_worker (server, fd, &req, dumped_interaction);
            if (job == JOB_CHILD)
                return 1;
        }
    }
    zygote_dispose_request (&req);
    if (job != JOB_TRACKED)
        close (fd);
    return 0;
}

static int
idle_timeout_ms (const struct zygote_server *server)
{
    uint64_t deadline;
    uint64_t now;
    if (!g_idle_timeout || server->active_jobs)
        return -1;
    deadline = server->last_active_ms + (uint64_t) g_idle_timeout * 1000ULL;
    now = monotonic_ms ();
    if (now >= deadline)
        return 0;
    return deadline - now > INT_MAX ? INT_MAX : (int) (deadline - now);
}

/* poll ignores negative descriptors. Keep a fixed pair per slot, so a
   wakeup can never be attributed to a new job that reused an old slot. */
static int
serve_jobs (struct zygote_server *server, int dumped_interaction)
{
    struct pollfd fds[2 + 2 * ZYGOTE_LIMIT_MAX_JOBS];
    int count = 2 + 2 * g_max_jobs;
    int i;

    for (i = 0; i < count; i++)
        fds[i].events = POLLIN;
    fds[0].fd = g_sig_pipe[0];
    while (!g_stop_requested) {
        int timeout;
        int ready;
        reap_children (server, WNOHANG);
        timeout = idle_timeout_ms (server);
        if (!timeout || (server->stopping && !server->active_jobs))
            break;

        fds[1].fd = server->stopping || server->active_jobs >= g_max_jobs
                  ? -1 : server->listen_fd;
        for (i = 0; i < g_max_jobs; i++) {
            fds[2 + 2 * i].fd = server->slots[i].reject_fd;
            fds[3 + 2 * i].fd = server->slots[i].client_fd;
        }
        ready = poll (fds, count, timeout);
        if (ready < 0 && errno != EINTR)
            break;
        if (ready <= 0)
            continue;
        if (fds[0].revents)
            drain_sig_pipe ();
        for (i = 0; i < g_max_jobs; i++) {
            if (fds[2 + 2 * i].revents)
                check_rejection (&server->slots[i]);
            if (fds[3 + 2 * i].revents)
                check_disconnect (&server->slots[i]);
        }
        if (!g_stop_requested && fds[1].revents && accept_request (server, dumped_interaction))
            return 1;
    }
    return 0;
}

/* Park after load_fmt_file(). A forked child resumes WEB main_body().
   The parent returns only on startup failure. */
int
bangtex_zygote_park (int dumped_interaction)
{
    struct stat bound_st;
    struct zygote_server server;
    int i;

    if (!g_serve_socket || !*g_serve_socket)
        return 0;
    ensure_stdio_open ();
    if (!zygote_snapshot_kpse_env ())
        goto startup_failed;
    if (!g_no_font_prewarm)
        bangtex_prewarm_font_manager ();
    fflush (stdout);
    fflush (stderr);

    memset (&server, 0, sizeof (server));
    for (i = 0; i < g_max_jobs; i++) {
        server.slots[i].client_fd = -1;
        server.slots[i].reject_fd = -1;
    }
    if (install_server_signals () != 0) {
        fprintf (stderr, "bangtex zygote: failed to install signals: %s\n", strerror (errno));
        goto startup_failed;
    }
    server.listen_fd = bind_listen_socket (g_serve_socket, &bound_st);
    if (server.listen_fd < 0)
        goto startup_failed;

    notify_ready_fd ();
    server.last_active_ms = monotonic_ms ();
    if (serve_jobs (&server, dumped_interaction))
        return 1;

    close (server.listen_fd);
    unlink_if_same_socket (g_serve_socket, &bound_st);
    if (g_stop_requested) {
        for (i = 0; i < g_max_jobs; i++) {
            if (server.slots[i].pid > 0)
                (void) kill (-server.slots[i].pid, SIGTERM);
        }
    }
    reap_children (&server, 0);
    _exit (0);

startup_failed:
    close_fd (&g_sig_pipe[1]);
    close_fd (&g_sig_pipe[0]);
    close_fd (&g_ready_fd);
    return 0;
}

#else /* !BANGTEX_HAVE_ZYGOTE */

int bangtex_zygote_warmup_p (void) { return 0; }
int bangtex_zygote_child_p (void) { return 0; }
int bangtex_zygote_park (int dumped_interaction) { (void) dumped_interaction; return 0; }
void bangtex_zygote_set_serve_socket (const char *path) { (void) path; }
const char *bangtex_zygote_get_serve_socket (void) { return NULL; }
void bangtex_zygote_set_ready_fd (int fd) { (void) fd; }
void bangtex_zygote_set_idle_timeout (int seconds) { (void) seconds; }
void bangtex_zygote_set_max_jobs (int max_jobs) { (void) max_jobs; }
void bangtex_zygote_set_no_font_prewarm (int flag) { (void) flag; }

#endif /* BANGTEX_HAVE_ZYGOTE */

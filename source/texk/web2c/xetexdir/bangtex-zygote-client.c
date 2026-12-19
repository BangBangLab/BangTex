/* Early native client and cold-start fallback, before Web2C maininit(). */

#if defined(__linux__) && !defined(WIN32)
#define _GNU_SOURCE
#endif

#include "bangtex-zygote-protocol.h"

#ifdef BANGTEX_HAVE_ZYGOTE

#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

struct client_options {
    const char *socket_path;
    int required;
    int bypass;
};

/* Skip values that would otherwise look like the first TeX input. */
static int
takes_argument (const char *name)
{
    static const char *const options[] = {
        "fmt", "efmt", "progname", "jobname", "output-directory",
        "output-driver", "papersize", "interaction", "synctex",
        "output-comment", "kpathsea-debug", "translate-file",
        "default-translate-file", "mktex", "no-mktex", "zygote-ready-fd",
        "zygote-idle-timeout", "zygote-max-jobs", NULL
    };
    int i;
    for (i = 0; options[i]; i++) {
        if (strcmp (name, options[i]) == 0)
            return 1;
    }
    return 0;
}

/* Consume only client options. Compact main's writable argv in place so
   the same argument vector serves both the socket and cold execution. */
static int
parse_client_options (int argc, char **argv, struct client_options *options)
{
    static const char socket_prefix[] = "zygote-socket=";
    static const char serve_prefix[] = "zygote-serve=";
    const char *required = getenv ("BANGTEX_ZYGOTE_REQUIRE");
    int out = 1;
    int i;

    options->socket_path = getenv ("BANGTEX_ZYGOTE_SOCKET");
    if (options->socket_path && !*options->socket_path)
        options->socket_path = NULL;
    options->required = required && strcmp (required, "1") == 0;
    options->bypass = 0;
    for (i = 1; i < argc; i++) {
        const char *arg = argv[i];
        const char *name;
        if (arg[0] != '-' || strcmp (arg, "--") == 0)
            break;
        name = arg + (arg[1] == '-' ? 2 : 1);
        if (strncmp (name, socket_prefix, sizeof (socket_prefix) - 1) == 0) {
            const char *path = name + sizeof (socket_prefix) - 1;
            options->socket_path = *path ? path : NULL;
            continue;
        }
        if (strcmp (name, "zygote-socket") == 0 && i + 1 < argc) {
            options->socket_path = argv[++i];
            continue;
        }
        if (strcmp (name, "zygote-require") == 0) {
            options->required = 1;
            continue;
        }
        if (strcmp (name, "ini") == 0 || strcmp (name, "help") == 0 ||
            strcmp (name, "version") == 0 || strcmp (name, "zygote-serve") == 0 ||
            strncmp (name, serve_prefix, sizeof (serve_prefix) - 1) == 0)
            options->bypass = 1;
        argv[out++] = argv[i];
        if (i + 1 < argc && takes_argument (name))
            argv[out++] = argv[++i];
    }
    while (i < argc)
        argv[out++] = argv[i++];
    argv[out] = NULL;
    return out;
}

static int
client_run_over_socket (const char *sock_path, char **argv,
                        uint32_t *resp_kind, uint32_t *resp_code)
{
    struct sockaddr_un addr;
    char cwd[PATH_MAX];
    size_t path_len = strlen (sock_path);
    int fd;
    int result = -1;

    if (!path_len || path_len >= sizeof (addr.sun_path) ||
        !getcwd (cwd, sizeof (cwd)))
        return -1;
    fd = socket (AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return -1;

    memset (&addr, 0, sizeof (addr));
    addr.sun_family = AF_UNIX;
    memcpy (addr.sun_path, sock_path, path_len + 1);
    if (connect (fd, (struct sockaddr *) &addr, sizeof (addr)) == 0) {
        mode_t mask = umask (0);
        (void) umask (mask);
        result = zygote_exchange_run (fd, mask & 0777U, cwd, argv, environ,
                                      resp_kind, resp_code);
    }
    close (fd);
    return result;
}

void
bangtex_zygote_maybe_client (int *argc_p, char ***argv_p)
{
    struct client_options options;
    uint32_t resp_kind;
    uint32_t resp_code;

    if (*argc_p <= 0)
        return;
    *argc_p = parse_client_options (*argc_p, *argv_p, &options);
    if (options.bypass || !options.socket_path)
        return;

    if (client_run_over_socket (options.socket_path, *argv_p, &resp_kind, &resp_code) == 0) {
        if (resp_kind == BANGTEX_ZYGOTE_RESP_EXITED)
            _exit ((int) resp_code);
        if (resp_kind == BANGTEX_ZYGOTE_RESP_SIGNALED)
            _exit (128 + (int) resp_code);
        if (options.required) {
            fprintf (stderr,
                     "bangtex: zygote at %s did not execute job (kind=%u code=%u)\n",
                     options.socket_path, (unsigned) resp_kind, (unsigned) resp_code);
            _exit (1);
        }
    } else if (options.required) {
        fprintf (stderr, "bangtex: failed to connect to zygote at %s\n", options.socket_path);
        _exit (1);
    }
}

#else
void bangtex_zygote_maybe_client (int *argc_p, char ***argv_p) { (void) argc_p; (void) argv_p; }
#endif

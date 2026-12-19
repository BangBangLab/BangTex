/* Private AF_UNIX transport. The caller always owns the connected socket. */
#ifndef BANGTEX_ZYGOTE_PROTOCOL_H
#define BANGTEX_ZYGOTE_PROTOCOL_H

#include "bangtex-zygote.h"

#ifdef BANGTEX_HAVE_ZYGOTE
#include <stdint.h>

struct zygote_request {
    uint32_t command;
    int stdio_fds[3];
    uint32_t umask_val;
    char *cwd;
    int argc;
    char **argv;
    char **env;
    unsigned char *payload;
};

enum zygote_read_result {
    ZYGOTE_READ_OK,
    ZYGOTE_READ_INVALID,
    ZYGOTE_READ_ERROR
};

/* Always dispose the request, even on a short read or an invalid frame.
   The forked child keeps its own copy for putenv() and Web2C's argv. */
extern enum zygote_read_result zygote_receive_request (int fd, struct zygote_request *req);
extern void zygote_dispose_request (struct zygote_request *req);
extern void zygote_send_response (int fd, uint32_t kind, uint32_t code);

/* Send the caller's stdio and wait for one reply. */
extern int zygote_exchange_run (int fd, uint32_t mask, const char *cwd,
                                char *const *argv, char *const *env,
                                uint32_t *kind, uint32_t *code);
#endif
#endif

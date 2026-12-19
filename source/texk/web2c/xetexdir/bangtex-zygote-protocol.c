/* BangTex Zygote v1 binary framing and descriptor transfer. */

#if defined(__linux__) && !defined(WIN32)
#define _GNU_SOURCE
#endif

#include "bangtex-zygote-protocol.h"

#ifdef BANGTEX_HAVE_ZYGOTE

#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

#define ZYGOTE_HEADER_BYTES      16
#define ZYGOTE_RESP_BYTES        12
#define ZYGOTE_MAX_PAYLOAD       (4U * 1024U * 1024U)
#define ZYGOTE_MAX_ARGC          16384U
#define ZYGOTE_MAX_ENVC          16384U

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

void
zygote_send_response (int fd, uint32_t kind, uint32_t code)
{
    unsigned char resp[ZYGOTE_RESP_BYTES];
    memcpy (resp, BANGTEX_ZYGOTE_RESP_MAGIC, 4);
    write_le32 (resp + 4, kind);
    write_le32 (resp + 8, code);
    (void) send_all (fd, resp, sizeof (resp));
}

/* A length prefix provides enough room for the trailing NUL. Move each
   string back over its own prefix, leaving the next field untouched. */
struct payload_reader {
    unsigned char *next;
    size_t remaining;
};

static int
take_number (struct payload_reader *reader, uint32_t *value)
{
    if (reader->remaining < 4)
        return 0;
    *value = read_le32 (reader->next);
    reader->next += 4;
    reader->remaining -= 4;
    return 1;
}

static char *
take_string (struct payload_reader *reader)
{
    char *str = (char *) reader->next;
    uint32_t len;
    if (!take_number (reader, &len) || len > reader->remaining)
        return NULL;
    memmove (str, reader->next, len);
    str[len] = '\0';
    reader->next += len;
    reader->remaining -= len;
    return str;
}

static int
take_vector (struct payload_reader *reader, uint32_t limit, char ***out)
{
    uint32_t count;
    uint32_t i;
    if (!take_number (reader, &count) || count > limit ||
        count > reader->remaining / 4)
        return -1;
    *out = calloc ((size_t) count + 1, sizeof (**out));
    if (!*out)
        return -1;
    for (i = 0; i < count; i++) {
        (*out)[i] = take_string (reader);
        if (!(*out)[i])
            return -1;
    }
    return (int) count;
}

static int
parse_run_payload (struct zygote_request *req, uint32_t len)
{
    struct payload_reader reader;
    reader.next = req->payload;
    reader.remaining = len;
    if (!take_number (&reader, &req->umask_val))
        return 0;
    req->cwd = take_string (&reader);
    if (!req->cwd || !*req->cwd)
        return 0;
    req->argc = take_vector (&reader, ZYGOTE_MAX_ARGC, &req->argv);
    return req->argc > 0 &&
           take_vector (&reader, ZYGOTE_MAX_ENVC, &req->env) >= 0 &&
           reader.remaining == 0;
}

/* SCM_RIGHTS can accompany any fragment of the header. Consume every
   delivered descriptor, even if the control buffer was truncated. */
static int
recv_header_and_fds (int fd, unsigned char *hdr, int fds[3])
{
    size_t got = 0;
    int count = 0;

    while (got < ZYGOTE_HEADER_BYTES) {
        struct msghdr msg;
        struct iovec iov;
        union {
            char buf[CMSG_SPACE (sizeof (int) * 3)];
            struct cmsghdr align;
        } ctrl;
        ssize_t n;
        struct cmsghdr *cmsg;

        memset (&msg, 0, sizeof (msg));
        iov.iov_base = hdr + got;
        iov.iov_len = ZYGOTE_HEADER_BYTES - got;
        msg.msg_iov = &iov;
        msg.msg_iovlen = 1;
        msg.msg_control = ctrl.buf;
        msg.msg_controllen = sizeof (ctrl.buf);

        n = recvmsg (fd, &msg, MSG_CMSG_CLOEXEC);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            return -1;
        got += (size_t) n;

        for (cmsg = CMSG_FIRSTHDR (&msg); cmsg; cmsg = CMSG_NXTHDR (&msg, cmsg)) {
            size_t off;
            if (cmsg->cmsg_level != SOL_SOCKET || cmsg->cmsg_type != SCM_RIGHTS)
                continue;
            for (off = 0; CMSG_LEN (off + sizeof (int)) <= cmsg->cmsg_len;
                 off += sizeof (int)) {
                int received;
                memcpy (&received, CMSG_DATA (cmsg) + off, sizeof (received));
                if (count < 3)
                    fds[count] = received;
                else
                    close (received);
                count++;
            }
        }
        if ((msg.msg_flags & MSG_CTRUNC) || count > 3)
            return -1;
    }
    return count;
}

enum zygote_read_result
zygote_receive_request (int fd, struct zygote_request *req)
{
    unsigned char hdr[ZYGOTE_HEADER_BYTES];
    uint32_t len;
    int count;

    memset (req, 0, sizeof (*req));
    req->stdio_fds[0] = req->stdio_fds[1] = req->stdio_fds[2] = -1;
    count = recv_header_and_fds (fd, hdr, req->stdio_fds);
    if (count < 0)
        return ZYGOTE_READ_ERROR;
    req->command = read_le32 (hdr + 8);
    len = read_le32 (hdr + 12);
    if (memcmp (hdr, BANGTEX_ZYGOTE_MAGIC, 4) != 0 ||
        read_le32 (hdr + 4) != BANGTEX_ZYGOTE_VERSION || len > ZYGOTE_MAX_PAYLOAD)
        return ZYGOTE_READ_INVALID;
    if (req->command == BANGTEX_ZYGOTE_CMD_PING ||
        req->command == BANGTEX_ZYGOTE_CMD_SHUTDOWN)
        return ZYGOTE_READ_OK;
    if (req->command != BANGTEX_ZYGOTE_CMD_RUN || count != 3 || !len)
        return ZYGOTE_READ_INVALID;

    req->payload = malloc (len);
    if (!req->payload || recv_all (fd, req->payload, len) != 0)
        return ZYGOTE_READ_ERROR;
    return parse_run_payload (req, len) ? ZYGOTE_READ_OK : ZYGOTE_READ_INVALID;
}

void
zygote_dispose_request (struct zygote_request *req)
{
    int i;
    for (i = 0; i < 3; i++) {
        if (req->stdio_fds[i] >= 0)
            close (req->stdio_fds[i]);
    }
    free (req->argv);
    free (req->env);
    free (req->payload);
}

static unsigned char *
put_string (unsigned char *p, const char *str)
{
    size_t len = strlen (str);
    write_le32 (p, (uint32_t) len);
    memcpy (p + 4, str, len);
    return p + 4 + len;
}

static unsigned char *
put_vector (unsigned char *p, char *const *items)
{
    unsigned char *start = p;
    uint32_t i;
    p += 4;
    for (i = 0; items && items[i]; i++)
        p = put_string (p, items[i]);
    write_le32 (start, i);
    return p;
}

static int
send_run_header (int fd, uint32_t len)
{
    unsigned char hdr[ZYGOTE_HEADER_BYTES];
    struct msghdr msg;
    struct iovec iov;
    int fds[3] = { 0, 1, 2 };
    union {
        char buf[CMSG_SPACE (sizeof (fds))];
        struct cmsghdr align;
    } ctrl;
    struct cmsghdr *cmsg;
    ssize_t sent;

    memcpy (hdr, BANGTEX_ZYGOTE_MAGIC, 4);
    write_le32 (hdr + 4, BANGTEX_ZYGOTE_VERSION);
    write_le32 (hdr + 8, BANGTEX_ZYGOTE_CMD_RUN);
    write_le32 (hdr + 12, len);

    memset (&msg, 0, sizeof (msg));
    memset (&ctrl, 0, sizeof (ctrl));
    iov.iov_base = hdr;
    iov.iov_len = sizeof (hdr);
    msg.msg_iov = &iov;
    msg.msg_iovlen = 1;
    msg.msg_control = ctrl.buf;
    msg.msg_controllen = sizeof (ctrl.buf);
    cmsg = CMSG_FIRSTHDR (&msg);
    cmsg->cmsg_level = SOL_SOCKET;
    cmsg->cmsg_type = SCM_RIGHTS;
    cmsg->cmsg_len = CMSG_LEN (sizeof (fds));
    memcpy (CMSG_DATA (cmsg), fds, sizeof (fds));

    /* Only send the descriptors once, even on a short write. */
    do {
        sent = sendmsg (fd, &msg, MSG_NOSIGNAL);
    } while (sent < 0 && errno == EINTR);
    if (sent <= 0)
        return -1;
    return send_all (fd, hdr + sent, sizeof (hdr) - (size_t) sent);
}

int
zygote_exchange_run (int fd, uint32_t mask, const char *cwd,
                     char *const *argv, char *const *env,
                     uint32_t *kind, uint32_t *code)
{
    unsigned char resp[ZYGOTE_RESP_BYTES];
    unsigned char *payload;
    unsigned char *p;
    size_t len = 16 + strlen (cwd);
    int i;
    int result;

    for (i = 0; argv[i]; i++)
        len += 4 + strlen (argv[i]);
    for (i = 0; env && env[i]; i++)
        len += 4 + strlen (env[i]);
    if (len > ZYGOTE_MAX_PAYLOAD)
        return -1;
    payload = malloc (len);
    if (!payload)
        return -1;

    write_le32 (payload, mask);
    p = put_string (payload + 4, cwd);
    p = put_vector (p, argv);
    put_vector (p, env);
    result = send_run_header (fd, (uint32_t) len);
    if (result == 0)
        result = send_all (fd, payload, len);
    free (payload);
    if (result != 0 || recv_all (fd, resp, sizeof (resp)) != 0 ||
        memcmp (resp, BANGTEX_ZYGOTE_RESP_MAGIC, 4) != 0)
        return -1;
    *kind = read_le32 (resp + 4);
    *code = read_le32 (resp + 8);
    return 0;
}

#endif /* BANGTEX_HAVE_ZYGOTE */

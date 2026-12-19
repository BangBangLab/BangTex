/* Format byte transport. File lookup, diagnostics and TeX state belong to
   the caller. The private descriptor is owned by the stream until gzdopen
   takes it, or until the optional producer has been joined. */
#include "bangtex-format.h"

#include <limits.h>
#include <stdlib.h>
#include <zlib.h>
#ifdef BANGTEX_HAVE_PREFETCH
#include "format-prefetch.h"
#include <fcntl.h>
#include <string.h>
#include <sys/stat.h>
#endif
#ifdef _WIN32
#include <io.h>
#define dup _dup
#define close _close
#define fileno _fileno
#else
#include <unistd.h>
#endif

struct bangtex_format_stream {
    gzFile file;
    int reading;
#ifdef BANGTEX_HAVE_PREFETCH
    bt_prefetch *prefetch;
    int fd;
#endif
};

#ifdef BANGTEX_HAVE_PREFETCH
/* One pending stream, owned exclusively by the main thread. The producer
   never touches Kpathsea, the recorder or the descriptor opened by WEB. */
static bangtexformat pending;
static struct stat snapshot;

enum prefetch_mode { PREFETCH_OFF, PREFETCH_AUTO, PREFETCH_FORCE };

static enum prefetch_mode
prefetch_mode(void)
{
    const char *option = getenv("BANGTEX_FMT_PREFETCH");
    if (!option)
        return PREFETCH_AUTO;
    return !strcmp(option, "1") ? PREFETCH_FORCE : PREFETCH_OFF;
}

static int
start_prefetch(bangtexformat stream, int fd, int automatic)
{
    stream->prefetch = bt_prefetch_start(fd, automatic);
    if (!stream->prefetch)
        return 0;
    stream->file = NULL;
    stream->fd = fd;
    stream->reading = 1;
    return 1;
}

static void
discard_hint(void)
{
    bangtex_format_close(&pending);
}

static int
same_input(int fd)
{
    struct stat st;
    return !fstat(fd, &st) && st.st_dev == snapshot.st_dev &&
           st.st_ino == snapshot.st_ino && st.st_size == snapshot.st_size &&
           st.st_mtim.tv_sec == snapshot.st_mtim.tv_sec &&
           st.st_mtim.tv_nsec == snapshot.st_mtim.tv_nsec &&
           st.st_ctim.tv_sec == snapshot.st_ctim.tv_sec &&
           st.st_ctim.tv_nsec == snapshot.st_ctim.tv_nsec;
}
#endif

void
bangtex_format_hint(const char *path)
{
#ifdef BANGTEX_HAVE_PREFETCH
    static int registered;
    size_t length;
    int fd;

    if (pending || !path || *path != '/' || prefetch_mode() == PREFETCH_OFF)
        return;
    length = strlen(path);
    if (length < 5 || strcmp(path + length - 4, ".fmt") ||
        lstat(path, &snapshot) || !S_ISREG(snapshot.st_mode) ||
        snapshot.st_size < 2 * BANGTEX_FORMAT_BUFFER_SIZE)
        return;
    /* A replacement between lstat and open must not block startup on a
       pipe or follow a new symlink. Recheck before starting the worker. */
    fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK | O_NOCTTY);
    if (fd < 0)
        return;
    if (!same_input(fd) || !(pending = malloc(sizeof *pending))) {
        close(fd);
        return;
    }
    if (!start_prefetch(pending, fd, 1)) {
        free(pending);
        pending = NULL;
        close(fd);
        return;
    }
    /* Errors before WEB opens a format must also join the worker. */
    if (!registered) {
        if (atexit(discard_hint))
            discard_hint();
        else
            registered = 1;
    }
#else
    (void)path;
#endif
}

bangtexformat
bangtex_format_open(FILE *fp, enum bangtex_format_mode mode)
{
    bangtexformat stream;
    int fd;
    const char *flags;

#ifdef BANGTEX_HAVE_PREFETCH
    enum prefetch_mode option = prefetch_mode();
    if (pending) {
        if (fp && mode == BANGTEX_FMT_READ && option != PREFETCH_OFF &&
            same_input(fileno(fp)) &&
            lseek(fileno(fp), 0, SEEK_CUR) == 0) {
            if (fclose(fp)) {
                discard_hint();
                return NULL;
            }
            stream = pending;
            pending = NULL;
            return stream;
        }
        discard_hint();
    }
#endif
    if (fp == NULL)
        return NULL;
    /* The caller has done no buffered I/O. Do not leave a FILE pointing at
       zlib's descriptor, which may be recycled immediately after gzclose. */
    fd = dup(fileno(fp));
    if (fclose(fp) != 0 || fd < 0) {
        if (fd >= 0)
            close(fd);
        return NULL;
    }
    stream = malloc(sizeof *stream);
    if (stream == NULL) {
        close(fd);
        return NULL;
    }
    stream->reading = mode == BANGTEX_FMT_READ;
#ifdef BANGTEX_HAVE_PREFETCH
    stream->prefetch = NULL;
    if (stream->reading && option != PREFETCH_OFF &&
        start_prefetch(stream, fd, option == PREFETCH_AUTO))
        return stream;
#endif
    flags = stream->reading ? "rb" : (mode == BANGTEX_FMT_PLAIN ? "wbT" : "wb");
    stream->file = gzdopen(fd, flags);
    if (stream->file == NULL) {
        close(fd);
        free(stream);
        return NULL;
    }
    if (gzbuffer(stream->file, BANGTEX_FORMAT_BUFFER_SIZE) != 0 ||
        (mode == BANGTEX_FMT_GZIP &&
         gzsetparams(stream->file, BANGTEX_FORMAT_GZIP_LEVEL, Z_DEFAULT_STRATEGY) != Z_OK)) {
        bangtex_format_close(&stream);
        return NULL;
    }
    return stream;
}

int
bangtex_format_bytes(int size, int count)
{
    if (size != 1 && size != 2 && size != 4 && size != 8 && size != 16)
        return -1;
    if (count < 0 || count > INT_MAX / size)
        return -1;
    return size * count;
}

int
bangtex_format_read(bangtexformat stream, void *buffer, int bytes)
{
    unsigned char *p = buffer;
    if (!stream || !stream->reading || bytes < 0 || (!p && bytes))
        return 0;
#ifdef BANGTEX_HAVE_PREFETCH
    if (stream->prefetch)
        return bt_prefetch_read(stream->prefetch, buffer, bytes);
#endif
    while (bytes > 0) {
        int n = gzread(stream->file, p, (unsigned)bytes);
        if (n <= 0)
            return 0;
        bytes -= n;
        p += n;
    }
    return 1;
}

int
bangtex_format_write(bangtexformat stream, const void *buffer, int bytes)
{
    const unsigned char *p = buffer;
    if (!stream || stream->reading || bytes < 0 || (!p && bytes))
        return 0;
    while (bytes > 0) {
        int n = gzwrite(stream->file, p, (unsigned)bytes);
        if (n <= 0)
            return 0;
        bytes -= n;
        p += n;
    }
    return 1;
}

int
bangtex_format_close(bangtexformat *owner)
{
    bangtexformat stream;
    int status;
    if (owner == NULL || *owner == NULL)
        return 1;
    stream = *owner;
    *owner = NULL;
#ifdef BANGTEX_HAVE_PREFETCH
    if (stream->prefetch) {
        int ok = bt_prefetch_finish(stream->prefetch);
        if (close(stream->fd))
            ok = 0;
        free(stream);
        return ok;
    }
#endif
    status = gzclose(stream->file);
    free(stream);
    return status == Z_OK;
}

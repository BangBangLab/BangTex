/* Format byte transport. File lookup, diagnostics and TeX state belong to
   the caller. The private descriptor is owned by the stream until gzdopen
   takes it, or until the optional producer has been joined. */
#include "bangtex-format.h"

#include <limits.h>
#include <stdlib.h>
#include <zlib.h>
#ifdef BANGTEX_HAVE_PREFETCH
#include "format-prefetch.h"
#include <string.h>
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

bangtexformat
bangtex_format_open(FILE *fp, enum bangtex_format_mode mode)
{
    bangtexformat stream;
    int fd;
    const char *flags;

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
    if (stream->reading) {
        const char *option = getenv("BANGTEX_FMT_PREFETCH");
        if (!option || !strcmp(option, "1")) {
            stream->prefetch = bt_prefetch_start(fd, !option);
            if (stream->prefetch) {
                stream->file = NULL;
                stream->fd = fd;
                return stream;
            }
        }
    }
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

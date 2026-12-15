/* GNU ld fault injection for the private module. No TeX or global fmtfile. */
#include "bangtex-format.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <zlib.h>

enum failure {
    NONE, DUP_FD, FILE_CLOSE, ALLOC, ADOPT, BUFFER, LEVEL, READ, WRITE, FINISH
};

static enum failure fault;
static int original, copy, stdio_closes, zlib_closes, transfers;

#define WRAP(name) extern __typeof__(name) __real_ ## name, __wrap_ ## name
WRAP(dup);
WRAP(fclose);
WRAP(malloc);
WRAP(gzdopen);
WRAP(gzbuffer);
WRAP(gzsetparams);
WRAP(gzclose);
WRAP(gzread);
WRAP(gzwrite);

int
__wrap_dup(int fd)
{
    assert(fd == original);
    copy = fault == DUP_FD ? -1 : __real_dup(fd);
    return copy;
}

int
__wrap_fclose(FILE *fp)
{
    int result;
    assert(fileno(fp) == original);
    ++stdio_closes;
    result = __real_fclose(fp);
    return fault == FILE_CLOSE ? EOF : result;
}

void *
__wrap_malloc(size_t size)
{
    return fault == ALLOC ? NULL : __real_malloc(size);
}

gzFile
__wrap_gzdopen(int fd, const char *mode)
{
    assert(fd == copy && fd != original && stdio_closes == 1);
    return fault == ADOPT ? NULL : __real_gzdopen(fd, mode);
}

int
__wrap_gzbuffer(gzFile gz, unsigned size)
{
    assert(size == BANGTEX_FORMAT_BUFFER_SIZE);
    return fault == BUFFER ? -1 : __real_gzbuffer(gz, size);
}

int
__wrap_gzsetparams(gzFile gz, int level, int strategy)
{
    assert(level == BANGTEX_FORMAT_GZIP_LEVEL && strategy == Z_DEFAULT_STRATEGY);
    return fault == LEVEL ? Z_STREAM_ERROR : __real_gzsetparams(gz, level, strategy);
}

int
__wrap_gzclose(gzFile gz)
{
    int status = __real_gzclose(gz);
    ++zlib_closes;
    return fault == FINISH ? Z_ERRNO : status;
}

int
__wrap_gzread(gzFile gz, void *p, unsigned size)
{
    if (++transfers == 2 && fault == READ)
        return -1;
    return __real_gzread(gz, p, size > 2 ? 2 : size);
}

int
__wrap_gzwrite(gzFile gz, const void *p, unsigned size)
{
    if (++transfers == 2 && fault == WRITE)
        return 0;
    return __real_gzwrite(gz, p, size > 3 ? 3 : size);
}

static bangtexformat
start(enum bangtex_format_mode mode, enum failure cause)
{
    FILE *fp = fopen("test.fmt", mode == BANGTEX_FMT_READ ? "rb" : "wb");
    assert(fp);
    original = fileno(fp);
    copy = -1;
    stdio_closes = zlib_closes = transfers = 0;
    fault = cause;
    return bangtex_format_open(fp, mode);
}

static void
released(int expected)
{
    assert(stdio_closes == 1 && zlib_closes == expected);
    assert(fcntl(original, F_GETFD) == -1 && errno == EBADF);
    if (copy >= 0)
        assert(fcntl(copy, F_GETFD) == -1 && errno == EBADF);
}

static void
finish(bangtexformat *stream)
{
    assert(bangtex_format_close(stream) == (fault != FINISH));
    assert(*stream == NULL && bangtex_format_close(stream));
    released(1);
}

int
main(void)
{
    static const char text[] = "abc\0\377def";
    char data[sizeof text];
    bangtexformat stream;
    int i;

    assert(bangtex_format_bytes(1, 0) == 0);
    assert(bangtex_format_bytes(16, 2) == 32);
    assert(bangtex_format_bytes(1, INT_MAX) == INT_MAX);
    assert(bangtex_format_bytes(0, 1) < 0);
    assert(bangtex_format_bytes(3, 1) < 0);
    assert(bangtex_format_bytes(-1, 0) < 0);
    assert(bangtex_format_bytes(8, -1) < 0);
    assert(bangtex_format_bytes(8, INT_MAX / 8 + 1) < 0);
    assert(!bangtex_format_open(NULL, BANGTEX_FMT_READ));
    for (i = DUP_FD; i <= LEVEL; ++i) {
        assert(!start(BANGTEX_FMT_GZIP, i));
        released(i >= BUFFER);
    }
    for (i = BANGTEX_FMT_GZIP; i <= BANGTEX_FMT_PLAIN; ++i) {
        stream = start(i, NONE);
        assert(stream && !bangtex_format_read(stream, data, sizeof data));
        assert(!bangtex_format_write(stream, data, -1));
        assert(bangtex_format_write(stream, NULL, 0));
        assert(bangtex_format_write(stream, text, sizeof text) && transfers == 3);
        finish(&stream);
        stream = start(BANGTEX_FMT_READ, NONE);
        assert(stream && !bangtex_format_write(stream, text, 1));
        assert(!bangtex_format_read(stream, data, -1));
        assert(bangtex_format_read(stream, data, sizeof data) && transfers == 5);
        assert(!memcmp(text, data, sizeof data));
        assert(!bangtex_format_read(stream, data, 1));
        finish(&stream);
        stream = start(BANGTEX_FMT_READ, READ);
        assert(!bangtex_format_read(stream, data, sizeof data) && transfers == 2);
        finish(&stream);
        stream = start(BANGTEX_FMT_READ, FINISH);
        finish(&stream);
        stream = start(i, WRITE);
        assert(!bangtex_format_write(stream, text, sizeof text) && transfers == 2);
        finish(&stream);
        stream = start(i, FINISH);
        finish(&stream);
    }
    return 0;
}

/* Blocking byte streams for private XeTeX format files. A gzip reader
   may prefetch privately. Only the calling thread sees the public handle. */
#ifndef BANGTEX_FORMAT_H
#define BANGTEX_FORMAT_H

#include <stdio.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct bangtex_format_stream *bangtexformat;
enum bangtex_format_mode {
    BANGTEX_FMT_READ, BANGTEX_FMT_GZIP, BANGTEX_FMT_PLAIN
};

/* Shared buffer size and compression level for synchronous and prefetch
   format transport, keeping gzread and prefetch error boundaries aligned. */
#define BANGTEX_FORMAT_BUFFER_SIZE (1U << 20)
#define BANGTEX_FORMAT_GZIP_LEVEL 1

/* Overlap an explicit absolute format with the first input lookup. Only
   bangtex_format_open may adopt it, after checking the actual input. */
void bangtex_format_hint(const char *path);

/* Takes ownership of an unused binary FILE even on failure. Returns NULL on
   failure. Each stream has one owner. No operation calls back into TeX. */
bangtexformat bangtex_format_open(FILE *, enum bangtex_format_mode);

/* Returns an exact byte count, or -1 for an invalid or oversized request. */
int bangtex_format_bytes(int item_size, int count);

/* Return 1 on success, 0 on failure. A failed transfer may have moved a
   prefix. Discard the stream and do not use partial data or retry in place. */
int bangtex_format_read(bangtexformat, void *, int bytes);
int bangtex_format_write(bangtexformat, const void *, int bytes);

/* Releases and clears the handle even on failure. Closing NULL succeeds. */
int bangtex_format_close(bangtexformat *);

#ifdef __cplusplus
}
#endif
#endif

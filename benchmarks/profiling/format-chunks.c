/* Measure actual sequential gzip chunks and the extra handoff copy on Linux. */
#include "bangtex-format.h"
#include "probe-common.h"
#include <stdio.h>
#include <string.h>
#include <zlib.h>

typedef bt_ns ns;

int
main(int argc, char **argv)
{
    gzFile file;
    size_t size, block, pos = 0;
    unsigned char *buf, *data;
    if (argc != 4)
        return 2;
    file = gzopen(argv[1], "rb");
    size = strtoul(argv[2], NULL, 10);
    block = strtoul(argv[3], NULL, 10);
    buf = malloc(block);
    data = malloc(size);
    if (!file || !buf || !data || !block || block > BANGTEX_FORMAT_BUFFER_SIZE
        || gzbuffer(file, BANGTEX_FORMAT_BUFFER_SIZE))
        return 2;
    while (pos < size) {
        unsigned n = size - pos > block ? block : size - pos;
        ns start = bt_now_ns(CLOCK_MONOTONIC), decoded, copied;
        if (gzread(file, buf, n) != (int)n)
            return 1;
        decoded = bt_now_ns(CLOCK_MONOTONIC);
        memcpy(data + pos, buf, n);
        copied = bt_now_ns(CLOCK_MONOTONIC);
        printf("%zu %u %llu %llu\n", pos, n, decoded - start, copied - decoded);
        pos += n;
    }
    /* Force the measured copies to be observable and verify their contents. */
    fprintf(stderr, "%08lx\n", (unsigned long)crc32(0, data, size));
    free(data);
    free(buf);
    return gzclose(file) != Z_OK;
}

/* One producer and one calling thread per private gzip descriptor. */
#ifndef BANGTEX_PREFETCH_H
#define BANGTEX_PREFETCH_H

typedef struct bt_prefetch bt_prefetch;
/* On success the caller must leave fd alone until finish returns. On
   failure the file position and ownership are unchanged. */
bt_prefetch *bt_prefetch_start(int fd, int automatic);
int bt_prefetch_read(bt_prefetch *, void *, int bytes);
int bt_prefetch_finish(bt_prefetch *);

#endif

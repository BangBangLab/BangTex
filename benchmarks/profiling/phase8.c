/* Linux experiment for fixed, private fixtures. Park a single-threaded TeX
   process at a requested input line. The child finishes the old edit. Only
   the test controller may release the parent after restoring the file prefix.
   Nothing from this process is serialized or linked into the release. */
#define EXTERN extern
#include "xetexd.h"
#include "phase6.h"
#include "phase-trace-common.h"
#include <dirent.h>
#include <sys/stat.h>
#include <sys/wait.h>

typedef bt_ns ns;
typedef struct {
    int fd;
    off_t offset;
    dev_t device;
    ino_t inode;
} position;

static FILE *events;
static int channel = -1, target_line, old_child;
static const char *target;
static struct stat requested;
static position positions[256];
static size_t used;

static ns
now_ns(void)
{
    return bt_now_ns_or_exit(CLOCK_MONOTONIC, 120);
}

static void __attribute__((constructor))
begin_experiment(void)
{
    const char *path = getenv("BT_EDIT_EVENTS");
    const char *fd = getenv("BT_EDIT_CHANNEL");
    if (!path) return;
    events = fopen(path, "w");
    if (!events) _exit(120);
    if (fd) {
        target = getenv("BT_EDIT_TARGET");
        channel = atoi(fd);
        target_line = getenv("BT_EDIT_LINE") ? atoi(getenv("BT_EDIT_LINE")) : 0;
        if (channel < 3 || target_line < 1 || !target || stat(target, &requested))
            _exit(120);
    }
}

void
btphase(int event, int argument)
{
    long long offset = -1;
    if (!events) return;
    if (event >= BT_EV_WRITE && event <= BT_EV_CLOSE && argument >= 0 && argument < 16
        && writeopen[argument])
        offset = ftello(writefile[argument]);
    /* Include the event order, actual stream position, page and input site. */
    if (fprintf(events, "%d %d %lld %d %d %d\n", event, argument, offset,
                totalpages, inopen, line) < 0)
        _exit(120);
}

static void
expect(char command)
{
    char ch;
    if ((read)(channel, &ch, 1) != 1 || ch != command) _exit(121);
}

/* fork shares the open file descriptions. Restore kernel offsets, keeping
   the parent's original stdio buffers, and reject replaced open files. */
static void
remember_positions(void)
{
    DIR *dir;
    struct dirent *item;
    struct stat st;
    int fd;
    position *p;
    dir = opendir("/proc/self/fd");
    if (!dir) _exit(122);
    while ((item = readdir(dir))) {
        if (item->d_name[0] == '.') continue;
        fd = atoi(item->d_name);
        if (fd == 0 || fd == channel || fd == dirfd(dir)) continue;
        if (used == sizeof(positions) / sizeof(positions[0])
            || fstat(fd, &st) || !S_ISREG(st.st_mode)) _exit(122);
        p = &positions[used++];
        p->fd = fd;
        p->device = st.st_dev;
        p->inode = st.st_ino;
        p->offset = lseek(fd, 0, SEEK_CUR);
        if (p->offset < 0) _exit(122);
    }
    closedir(dir);
}

static void
restore_positions(void)
{
    struct stat st;
    position *p;
    size_t i;
    for (i = 0; i < used; ++i) {
        p = &positions[i];
        if (fstat(p->fd, &st) || p->device != st.st_dev || p->inode != st.st_ino
            || !st.st_nlink || lseek(p->fd, p->offset, SEEK_SET) != p->offset)
            _exit(123);
    }
}

static void
measure_child(void)
{
    char row[256];
    FILE *f;
    unsigned long dirty = 0, rss = 0;
    if (!old_child) return;
    f = fopen("/proc/self/smaps_rollup", "r");
    if (!f) _exit(124);
    while (fgets(row, sizeof(row), f)) {
        if (sscanf(row, "Private_Dirty: %lu", &dirty) == 1) continue;
        if (sscanf(row, "Rss: %lu", &rss) == 1) continue;
    }
    fclose(f);
    if (dprintf(channel, "memory %lu %lu\n", dirty, rss) < 0) _exit(124);
}

static void
branch(UFILE *f)
{
    pid_t child, finished;
    int status;
    off_t offset;
    ns start, prepare, copy;
    start = now_ns();
    offset = ftello(f->f);
    if (offset < 0 || f->conversionData || f->savedChar != -1 || f->skipNextLF
        || fflush(NULL)) _exit(125);
    remember_positions();
    prepare = now_ns() - start;
    if (dprintf(channel, "ready %lld %zu %llu\n",
                (long long)offset, used, prepare) < 0) _exit(125);
    expect('C');
    start = now_ns();
    child = fork();
    if (child < 0) _exit(126);
    if (child == 0) {
        old_child = 1;
        target = NULL;
        if (atexit(measure_child)) _exit(126);
        return;
    }
    copy = now_ns() - start;
    do {
        finished = waitpid(child, &status, 0);
    } while (finished < 0 && errno == EINTR);
    if (finished != child || !WIFEXITED(status)
        || dprintf(channel, "finished %d %llu\n", WEXITSTATUS(status), copy) < 0)
        _exit(126);
    expect('R');
    start = now_ns();
    restore_positions();
    /* Discard any old read-ahead past the verified byte prefix. */
    if (!freopen(target, "rb", f->f) || fseeko(f->f, offset, SEEK_SET)) _exit(127);
    target = NULL;
    if (dprintf(channel, "restored %llu\n", now_ns() - start) < 0) _exit(127);
    close(channel);
    channel = -1;
}

BT_WRAP_DECL(input_line);
int
__wrap_input_line(UFILE *f)
{
    struct stat st;
    if (target && line == target_line && inopen && f == inputfile[inopen]
        && !fstat(fileno(f->f), &st) && st.st_dev == requested.st_dev
        && st.st_ino == requested.st_ino)
        branch(f);
    return __real_input_line(f);
}

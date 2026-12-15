// Standalone calibration only. No TeX code or font objects in either thread.
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstring>
#include <mutex>
#include <thread>
#include <vector>

using Clock = std::chrono::steady_clock;

static double elapsed(Clock::time_point begin, int count)
{
    return std::chrono::duration<double, std::nano>(Clock::now() - begin).count() / count;
}

// One producer and one consumer. The sequence numbers themselves are the
// payload and result. No thread creation is charged to the timed loop.
static double handoff(int window)
{
    const int count = 16000;
    std::mutex mutex;
    std::condition_variable ready, done;
    int sent = 0;
    int received = 0;
    bool started = false;
    std::thread worker([&] {
        std::unique_lock<std::mutex> lock(mutex);
        started = true;
        done.notify_one();
        while (received < count) {
            ready.wait(lock, [&] { return received < sent; });
            ++received;
            lock.unlock();
            done.notify_one();
            lock.lock();
        }
    });

    std::unique_lock<std::mutex> lock(mutex);
    done.wait(lock, [&] { return started; });
    auto begin = Clock::now();
    while (sent < count) {
        done.wait(lock, [&] { return sent - received < window; });
        ++sent;
        lock.unlock();
        ready.notify_one();
        lock.lock();
    }
    done.wait(lock, [&] { return received == count; });
    double ns = elapsed(begin, count);
    lock.unlock();
    worker.join();
    return ns;
}

static double copyCost()
{
    const int size = 64;
    const int count = 1000000;
    std::vector<char> src(4096 * size, 'a');
    std::vector<char> dest(src.size());
    void *(*volatile copy)(void *, const void *, size_t) = std::memcpy;
    auto begin = Clock::now();
    for (int i = 0; i < count; ++i) {
        int offset = (i % 4096) * size;
        copy(dest.data() + offset, src.data() + offset, size);
    }
    return elapsed(begin, count);
}

int main()
{
    std::puts("[");
    for (int i = 0; i < 7; ++i) {
        double busy = handoff(64);
        double idle = handoff(1);
        std::printf("  {\"window64_ns\": %.3f, \"window1_ns\": %.3f, \"copy64_ns\": %.3f}%s\n",
                    busy, idle, copyCost(), i == 6 ? "" : ",");
    }
    std::puts("]");
}

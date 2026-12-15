/* Native C preamble cache validator for BangTex.
 *
 * Replaces cold-CLI Python fc-list/fc-conflist subprocesses and serial Python
 * hashing with direct libfontconfig queries, hardware-accelerated SHA-256
 * (x86-64 SHA-NI with portable C fallback), native directory traversal, and
 * pthread overlap between Fontconfig verification and full-byte file hashing.
 *
 * Subcommands:
 *   font-state    Emit JSON {"fonts": "<sha256>", "configs": [[path, sha256], ...]}
 *   verify-cache  Read NUL-delimited manifest on stdin and verify all entries in
 *                 parallel against libfontconfig, filesystem hashes, lstat, and
 *                 directory_state; exit 0 with "OK\n" iff every check matches.
 *   hash-files    Read NUL-delimited file paths on stdin, print <sha256>\0 each.
 *   dir-state     Read D\0<0|1>\0<dir>\0 ... E\0 on stdin, print <sha256>\n.
 */

#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <fontconfig/fontconfig.h>
#include <limits.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
#include <cpuid.h>
#include <immintrin.h>
#define BANGTEX_HAVE_SHANI_CODE 1
#else
#define BANGTEX_HAVE_SHANI_CODE 0
#endif

/* =========================================================================
 * SHA-256 (FIPS 180-4) with runtime-dispatched x86-64 SHA-NI acceleration
 * ========================================================================= */

typedef struct {
    uint32_t state[8];
    uint64_t total_len;
    uint8_t buf[64];
    size_t buf_len;
} sha256_ctx;

static int use_shani = 0;

static const uint32_t sha256_k[64] = {
    0x428a2f98U, 0x71374491U, 0xb5c0fbcfU, 0xe9b5dba5U,
    0x3956c25bU, 0x59f111f1U, 0x923f82a4U, 0xab1c5ed5U,
    0xd807aa98U, 0x12835b01U, 0x243185beU, 0x550c7dc3U,
    0x72be5d74U, 0x80deb1feU, 0x9bdc06a7U, 0xc19bf174U,
    0xe49b69c1U, 0xefbe4786U, 0x0fc19dc6U, 0x240ca1ccU,
    0x2de92c6fU, 0x4a7484aaU, 0x5cb0a9dcU, 0x76f988daU,
    0x983e5152U, 0xa831c66dU, 0xb00327c8U, 0xbf597fc7U,
    0xc6e00bf3U, 0xd5a79147U, 0x06ca6351U, 0x14292967U,
    0x27b70a85U, 0x2e1b2138U, 0x4d2c6dfcU, 0x53380d13U,
    0x650a7354U, 0x766a0abbU, 0x81c2c92eU, 0x92722c85U,
    0xa2bfe8a1U, 0xa81a664bU, 0xc24b8b70U, 0xc76c51a3U,
    0xd192e819U, 0xd6990624U, 0xf40e3585U, 0x106aa070U,
    0x19a4c116U, 0x1e376c08U, 0x2748774cU, 0x34b0bcb5U,
    0x391c0cb3U, 0x4ed8aa4aU, 0x5b9cca4fU, 0x682e6ff3U,
    0x748f82eeU, 0x78a5636fU, 0x84c87814U, 0x8cc70208U,
    0x90befffaU, 0xa4506cebU, 0xbef9a3f7U, 0xc67178f2U
};

static inline uint32_t
rotr32 (uint32_t x, unsigned int n)
{
    return (x >> n) | (x << (32U - n));
}

static void
sha256_transform_scalar (uint32_t state[8], const uint8_t *data, size_t blocks)
{
    uint32_t w[64];
    size_t b;

    for (b = 0; b < blocks; b++, data += 64) {
        uint32_t a, b0, c, d, e, f, g, h;
        int i;

        for (i = 0; i < 16; i++) {
            w[i] = ((uint32_t) data[i * 4] << 24)
                 | ((uint32_t) data[i * 4 + 1] << 16)
                 | ((uint32_t) data[i * 4 + 2] << 8)
                 | ((uint32_t) data[i * 4 + 3]);
        }
        for (i = 16; i < 64; i++) {
            uint32_t s0 = rotr32 (w[i - 15], 7) ^ rotr32 (w[i - 15], 18) ^ (w[i - 15] >> 3);
            uint32_t s1 = rotr32 (w[i - 2], 17) ^ rotr32 (w[i - 2], 19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16] + s0 + w[i - 7] + s1;
        }

        a = state[0];
        b0 = state[1];
        c = state[2];
        d = state[3];
        e = state[4];
        f = state[5];
        g = state[6];
        h = state[7];

        for (i = 0; i < 64; i++) {
            uint32_t s1 = rotr32 (e, 6) ^ rotr32 (e, 11) ^ rotr32 (e, 25);
            uint32_t ch = (e & f) ^ ((~e) & g);
            uint32_t temp1 = h + s1 + ch + sha256_k[i] + w[i];
            uint32_t s0 = rotr32 (a, 2) ^ rotr32 (a, 13) ^ rotr32 (a, 22);
            uint32_t maj = (a & b0) ^ (a & c) ^ (b0 & c);
            uint32_t temp2 = s0 + maj;

            h = g;
            g = f;
            f = e;
            e = d + temp1;
            d = c;
            c = b0;
            b0 = a;
            a = temp1 + temp2;
        }

        state[0] += a;
        state[1] += b0;
        state[2] += c;
        state[3] += d;
        state[4] += e;
        state[5] += f;
        state[6] += g;
        state[7] += h;
    }
}

#if BANGTEX_HAVE_SHANI_CODE
__attribute__((target("sha,sse4.1")))
static void
sha256_transform_shani (uint32_t state[8], const uint8_t *data, size_t blocks)
{
    __m128i state0, state1, abef_save, cdgh_save;
    __m128i msg, tmp, msg0, msg1, msg2, msg3;
    const __m128i shuf_mask = _mm_set_epi64x (
        (long long) 0x0c0d0e0f08090a0bULL,
        (long long) 0x0405060700010203ULL);
    size_t b;

    /* Load initial state into ABEF (state0) and CDGH (state1). */
    tmp = _mm_loadu_si128 ((const __m128i *) &state[0]); /* D C B A */
    state1 = _mm_loadu_si128 ((const __m128i *) &state[4]); /* H G F E */
    tmp = _mm_shuffle_epi32 (tmp, 0xB1);        /* C D A B */
    state1 = _mm_shuffle_epi32 (state1, 0x1B);  /* E F G H */
    state0 = _mm_alignr_epi8 (tmp, state1, 8);  /* A B E F */
    state1 = _mm_blend_epi16 (state1, tmp, 0xF0); /* C D G H */

    for (b = 0; b < blocks; b++, data += 64) {
        abef_save = state0;
        cdgh_save = state1;

        /* Rounds 0..3 */
        msg = _mm_loadu_si128 ((const __m128i *) (data + 0));
        msg0 = _mm_shuffle_epi8 (msg, shuf_mask);
        msg = _mm_add_epi32 (msg0, _mm_set_epi32 ((int) 0xe9b5dba5U, (int) 0xb5c0fbcfU,
                                                  (int) 0x71374491U, (int) 0x428a2f98U));
        state1 = _mm_sha256rnds2_epu32 (state1, state0, msg);
        msg = _mm_shuffle_epi32 (msg, 0x0E);
        state0 = _mm_sha256rnds2_epu32 (state0, state1, msg);

        /* Rounds 4..7 */
        msg1 = _mm_loadu_si128 ((const __m128i *) (data + 16));
        msg1 = _mm_shuffle_epi8 (msg1, shuf_mask);
        msg = _mm_add_epi32 (msg1, _mm_set_epi32 ((int) 0xab1c5ed5U, (int) 0x923f82a4U,
                                                  (int) 0x59f111f1U, (int) 0x3956c25bU));
        state1 = _mm_sha256rnds2_epu32 (state1, state0, msg);
        msg = _mm_shuffle_epi32 (msg, 0x0E);
        state0 = _mm_sha256rnds2_epu32 (state0, state1, msg);
        msg0 = _mm_sha256msg1_epu32 (msg0, msg1);

        /* Rounds 8..11 */
        msg2 = _mm_loadu_si128 ((const __m128i *) (data + 32));
        msg2 = _mm_shuffle_epi8 (msg2, shuf_mask);
        msg = _mm_add_epi32 (msg2, _mm_set_epi32 ((int) 0x550c7dc3U, (int) 0x243185beU,
                                                  (int) 0x12835b01U, (int) 0xd807aa98U));
        state1 = _mm_sha256rnds2_epu32 (state1, state0, msg);
        msg = _mm_shuffle_epi32 (msg, 0x0E);
        state0 = _mm_sha256rnds2_epu32 (state0, state1, msg);
        msg1 = _mm_sha256msg1_epu32 (msg1, msg2);

        /* Rounds 12..15 */
        msg3 = _mm_loadu_si128 ((const __m128i *) (data + 48));
        msg3 = _mm_shuffle_epi8 (msg3, shuf_mask);
        msg = _mm_add_epi32 (msg3, _mm_set_epi32 ((int) 0xc19bf174U, (int) 0x9bdc06a7U,
                                                  (int) 0x80deb1feU, (int) 0x72be5d74U));
        state1 = _mm_sha256rnds2_epu32 (state1, state0, msg);
        tmp = _mm_alignr_epi8 (msg3, msg2, 4);
        msg0 = _mm_add_epi32 (msg0, tmp);
        msg0 = _mm_sha256msg2_epu32 (msg0, msg3);
        msg = _mm_shuffle_epi32 (msg, 0x0E);
        state0 = _mm_sha256rnds2_epu32 (state0, state1, msg);
        msg2 = _mm_sha256msg1_epu32 (msg2, msg3);

        /* Rounds 16..19 */
        msg = _mm_add_epi32 (msg0, _mm_set_epi32 ((int) 0x240ca1ccU, (int) 0x0fc19dc6U,
                                                  (int) 0xefbe4786U, (int) 0xe49b69c1U));
        state1 = _mm_sha256rnds2_epu32 (state1, state0, msg);
        tmp = _mm_alignr_epi8 (msg0, msg3, 4);
        msg1 = _mm_add_epi32 (msg1, tmp);
        msg1 = _mm_sha256msg2_epu32 (msg1, msg0);
        msg = _mm_shuffle_epi32 (msg, 0x0E);
        state0 = _mm_sha256rnds2_epu32 (state0, state1, msg);
        msg3 = _mm_sha256msg1_epu32 (msg3, msg0);

        /* Rounds 20..23 */
        msg = _mm_add_epi32 (msg1, _mm_set_epi32 ((int) 0x76f988daU, (int) 0x5cb0a9dcU,
                                                  (int) 0x4a7484aaU, (int) 0x2de92c6fU));
        state1 = _mm_sha256rnds2_epu32 (state1, state0, msg);
        tmp = _mm_alignr_epi8 (msg1, msg0, 4);
        msg2 = _mm_add_epi32 (msg2, tmp);
        msg2 = _mm_sha256msg2_epu32 (msg2, msg1);
        msg = _mm_shuffle_epi32 (msg, 0x0E);
        state0 = _mm_sha256rnds2_epu32 (state0, state1, msg);
        msg0 = _mm_sha256msg1_epu32 (msg0, msg1);

        /* Rounds 24..27 */
        msg = _mm_add_epi32 (msg2, _mm_set_epi32 ((int) 0xbf597fc7U, (int) 0xb00327c8U,
                                                  (int) 0xa831c66dU, (int) 0x983e5152U));
        state1 = _mm_sha256rnds2_epu32 (state1, state0, msg);
        tmp = _mm_alignr_epi8 (msg2, msg1, 4);
        msg3 = _mm_add_epi32 (msg3, tmp);
        msg3 = _mm_sha256msg2_epu32 (msg3, msg2);
        msg = _mm_shuffle_epi32 (msg, 0x0E);
        state0 = _mm_sha256rnds2_epu32 (state0, state1, msg);
        msg1 = _mm_sha256msg1_epu32 (msg1, msg2);

        /* Rounds 28..31 */
        msg = _mm_add_epi32 (msg3, _mm_set_epi32 ((int) 0x14292967U, (int) 0x06ca6351U,
                                                  (int) 0xd5a79147U, (int) 0xc6e00bf3U));
        state1 = _mm_sha256rnds2_epu32 (state1, state0, msg);
        tmp = _mm_alignr_epi8 (msg3, msg2, 4);
        msg0 = _mm_add_epi32 (msg0, tmp);
        msg0 = _mm_sha256msg2_epu32 (msg0, msg3);
        msg = _mm_shuffle_epi32 (msg, 0x0E);
        state0 = _mm_sha256rnds2_epu32 (state0, state1, msg);
        msg2 = _mm_sha256msg1_epu32 (msg2, msg3);

        /* Rounds 32..35 */
        msg = _mm_add_epi32 (msg0, _mm_set_epi32 ((int) 0x53380d13U, (int) 0x4d2c6dfcU,
                                                  (int) 0x2e1b2138U, (int) 0x27b70a85U));
        state1 = _mm_sha256rnds2_epu32 (state1, state0, msg);
        tmp = _mm_alignr_epi8 (msg0, msg3, 4);
        msg1 = _mm_add_epi32 (msg1, tmp);
        msg1 = _mm_sha256msg2_epu32 (msg1, msg0);
        msg = _mm_shuffle_epi32 (msg, 0x0E);
        state0 = _mm_sha256rnds2_epu32 (state0, state1, msg);
        msg3 = _mm_sha256msg1_epu32 (msg3, msg0);

        /* Rounds 36..39 */
        msg = _mm_add_epi32 (msg1, _mm_set_epi32 ((int) 0x92722c85U, (int) 0x81c2c92eU,
                                                  (int) 0x766a0abbU, (int) 0x650a7354U));
        state1 = _mm_sha256rnds2_epu32 (state1, state0, msg);
        tmp = _mm_alignr_epi8 (msg1, msg0, 4);
        msg2 = _mm_add_epi32 (msg2, tmp);
        msg2 = _mm_sha256msg2_epu32 (msg2, msg1);
        msg = _mm_shuffle_epi32 (msg, 0x0E);
        state0 = _mm_sha256rnds2_epu32 (state0, state1, msg);
        msg0 = _mm_sha256msg1_epu32 (msg0, msg1);

        /* Rounds 40..43 */
        msg = _mm_add_epi32 (msg2, _mm_set_epi32 ((int) 0xc76c51a3U, (int) 0xc24b8b70U,
                                                  (int) 0xa81a664bU, (int) 0xa2bfe8a1U));
        state1 = _mm_sha256rnds2_epu32 (state1, state0, msg);
        tmp = _mm_alignr_epi8 (msg2, msg1, 4);
        msg3 = _mm_add_epi32 (msg3, tmp);
        msg3 = _mm_sha256msg2_epu32 (msg3, msg2);
        msg = _mm_shuffle_epi32 (msg, 0x0E);
        state0 = _mm_sha256rnds2_epu32 (state0, state1, msg);
        msg1 = _mm_sha256msg1_epu32 (msg1, msg2);

        /* Rounds 44..47 */
        msg = _mm_add_epi32 (msg3, _mm_set_epi32 ((int) 0x106aa070U, (int) 0xf40e3585U,
                                                  (int) 0xd6990624U, (int) 0xd192e819U));
        state1 = _mm_sha256rnds2_epu32 (state1, state0, msg);
        tmp = _mm_alignr_epi8 (msg3, msg2, 4);
        msg0 = _mm_add_epi32 (msg0, tmp);
        msg0 = _mm_sha256msg2_epu32 (msg0, msg3);
        msg = _mm_shuffle_epi32 (msg, 0x0E);
        state0 = _mm_sha256rnds2_epu32 (state0, state1, msg);
        msg2 = _mm_sha256msg1_epu32 (msg2, msg3);

        /* Rounds 48..51 */
        msg = _mm_add_epi32 (msg0, _mm_set_epi32 ((int) 0x34b0bcb5U, (int) 0x2748774cU,
                                                  (int) 0x1e376c08U, (int) 0x19a4c116U));
        state1 = _mm_sha256rnds2_epu32 (state1, state0, msg);
        tmp = _mm_alignr_epi8 (msg0, msg3, 4);
        msg1 = _mm_add_epi32 (msg1, tmp);
        msg1 = _mm_sha256msg2_epu32 (msg1, msg0);
        msg = _mm_shuffle_epi32 (msg, 0x0E);
        state0 = _mm_sha256rnds2_epu32 (state0, state1, msg);
        msg3 = _mm_sha256msg1_epu32 (msg3, msg0);

        /* Rounds 52..55 */
        msg = _mm_add_epi32 (msg1, _mm_set_epi32 ((int) 0x682e6ff3U, (int) 0x5b9cca4fU,
                                                  (int) 0x4ed8aa4aU, (int) 0x391c0cb3U));
        state1 = _mm_sha256rnds2_epu32 (state1, state0, msg);
        tmp = _mm_alignr_epi8 (msg1, msg0, 4);
        msg2 = _mm_add_epi32 (msg2, tmp);
        msg2 = _mm_sha256msg2_epu32 (msg2, msg1);
        msg = _mm_shuffle_epi32 (msg, 0x0E);
        state0 = _mm_sha256rnds2_epu32 (state0, state1, msg);

        /* Rounds 56..59 */
        msg = _mm_add_epi32 (msg2, _mm_set_epi32 ((int) 0x8cc70208U, (int) 0x84c87814U,
                                                  (int) 0x78a5636fU, (int) 0x748f82eeU));
        state1 = _mm_sha256rnds2_epu32 (state1, state0, msg);
        tmp = _mm_alignr_epi8 (msg2, msg1, 4);
        msg3 = _mm_add_epi32 (msg3, tmp);
        msg3 = _mm_sha256msg2_epu32 (msg3, msg2);
        msg = _mm_shuffle_epi32 (msg, 0x0E);
        state0 = _mm_sha256rnds2_epu32 (state0, state1, msg);

        /* Rounds 60..63 */
        msg = _mm_add_epi32 (msg3, _mm_set_epi32 ((int) 0xc67178f2U, (int) 0xbef9a3f7U,
                                                  (int) 0xa4506cebU, (int) 0x90befffaU));
        state1 = _mm_sha256rnds2_epu32 (state1, state0, msg);
        msg = _mm_shuffle_epi32 (msg, 0x0E);
        state0 = _mm_sha256rnds2_epu32 (state0, state1, msg);

        state0 = _mm_add_epi32 (state0, abef_save);
        state1 = _mm_add_epi32 (state1, cdgh_save);
    }

    /* Unpack ABEF (state0) and CDGH (state1) back into state[0..7]. */
    tmp = _mm_shuffle_epi32 (state0, 0x1B);       /* F E B A */
    state1 = _mm_shuffle_epi32 (state1, 0xB1);    /* D C H G */
    state0 = _mm_blend_epi16 (tmp, state1, 0xF0); /* D C B A */
    state1 = _mm_alignr_epi8 (state1, tmp, 8);    /* H G F E */

    _mm_storeu_si128 ((__m128i *) &state[0], state0);
    _mm_storeu_si128 ((__m128i *) &state[4], state1);
}
#endif

static void
sha256_init_cpu (void)
{
#if BANGTEX_HAVE_SHANI_CODE
    unsigned int eax = 0, ebx = 0, ecx = 0, edx = 0;
    if (__get_cpuid (1, &eax, &ebx, &ecx, &edx) && (ecx & (1U << 19))) {
        if (__get_cpuid_count (7, 0, &eax, &ebx, &ecx, &edx) && (ebx & (1U << 29)))
            use_shani = 1;
    }
#endif
}

static void
sha256_init (sha256_ctx *ctx)
{
    ctx->state[0] = 0x6a09e667U;
    ctx->state[1] = 0xbb67ae85U;
    ctx->state[2] = 0x3c6ef372U;
    ctx->state[3] = 0xa54ff53aU;
    ctx->state[4] = 0x510e527fU;
    ctx->state[5] = 0x9b05688cU;
    ctx->state[6] = 0x1f83d9abU;
    ctx->state[7] = 0x5be0cd19U;
    ctx->total_len = 0;
    ctx->buf_len = 0;
}

static void
sha256_blocks (uint32_t state[8], const uint8_t *data, size_t blocks)
{
#if BANGTEX_HAVE_SHANI_CODE
    if (use_shani) {
        sha256_transform_shani (state, data, blocks);
        return;
    }
#endif
    sha256_transform_scalar (state, data, blocks);
}

static void
sha256_update (sha256_ctx *ctx, const void *ptr, size_t len)
{
    const uint8_t *data = (const uint8_t *) ptr;

    ctx->total_len += (uint64_t) len;
    if (ctx->buf_len > 0) {
        size_t take = 64 - ctx->buf_len;
        if (len < take) {
            memcpy (ctx->buf + ctx->buf_len, data, len);
            ctx->buf_len += len;
            return;
        }
        memcpy (ctx->buf + ctx->buf_len, data, take);
        sha256_blocks (ctx->state, ctx->buf, 1);
        data += take;
        len -= take;
        ctx->buf_len = 0;
    }
    if (len >= 64) {
        size_t blocks = len >> 6;
        sha256_blocks (ctx->state, data, blocks);
        data += blocks << 6;
        len &= 63;
    }
    if (len > 0) {
        memcpy (ctx->buf, data, len);
        ctx->buf_len = len;
    }
}

static void
sha256_final_hex (sha256_ctx *ctx, char out_hex[65])
{
    static const char hex[] = "0123456789abcdef";
    uint64_t bit_len = ctx->total_len * 8ULL;
    uint8_t pad[128];
    size_t pad_len;
    int i;

    pad_len = (ctx->buf_len < 56) ? (56 - ctx->buf_len) : (120 - ctx->buf_len);
    memset (pad, 0, pad_len);
    pad[0] = 0x80;
    for (i = 0; i < 8; i++)
        pad[pad_len + i] = (uint8_t) (bit_len >> (56 - i * 8));
    sha256_update (ctx, pad, pad_len + 8);

    for (i = 0; i < 8; i++) {
        uint32_t v = ctx->state[i];
        out_hex[i * 8 + 0] = hex[(v >> 28) & 0xFU];
        out_hex[i * 8 + 1] = hex[(v >> 24) & 0xFU];
        out_hex[i * 8 + 2] = hex[(v >> 20) & 0xFU];
        out_hex[i * 8 + 3] = hex[(v >> 16) & 0xFU];
        out_hex[i * 8 + 4] = hex[(v >> 12) & 0xFU];
        out_hex[i * 8 + 5] = hex[(v >> 8) & 0xFU];
        out_hex[i * 8 + 6] = hex[(v >> 4) & 0xFU];
        out_hex[i * 8 + 7] = hex[v & 0xFU];
    }
    out_hex[64] = '\0';
}

static int
sha256_file (const char *path, int forbid_symlink, char out_hex[65])
{
    struct stat st;
    int flags = O_RDONLY;
    int fd;
    uint8_t buf[65536];
    sha256_ctx ctx;
    ssize_t n;

    if (forbid_symlink) {
        if (lstat (path, &st) != 0)
            return -1;
        if (!S_ISREG (st.st_mode))
            return -1;
        flags |= O_NOFOLLOW;
    }

    fd = open (path, flags);
    if (fd < 0)
        return -1;
    if (fstat (fd, &st) != 0 || !S_ISREG (st.st_mode)) {
        close (fd);
        return -1;
    }

    sha256_init (&ctx);
    for (;;) {
        n = read (fd, buf, sizeof (buf));
        if (n > 0) {
            sha256_update (&ctx, buf, (size_t) n);
        } else if (n == 0) {
            break;
        } else if (errno != EINTR) {
            close (fd);
            return -1;
        }
    }
    close (fd);
    sha256_final_hex (&ctx, out_hex);
    return 0;
}

/* =========================================================================
 * Dynamic growable byte buffer + Python-compatible JSON string escaping
 * ========================================================================= */

typedef struct {
    char *data;
    size_t len;
    size_t cap;
} strbuf;

static int
sb_reserve (strbuf *sb, size_t extra)
{
    size_t need = sb->len + extra + 1;
    size_t ncap;
    char *p;

    if (need <= sb->cap)
        return 0;
    ncap = sb->cap ? sb->cap * 2 : 1024;
    while (ncap < need)
        ncap *= 2;
    p = (char *) realloc (sb->data, ncap);
    if (!p)
        return -1;
    sb->data = p;
    sb->cap = ncap;
    return 0;
}

static int
sb_append (strbuf *sb, const char *s, size_t n)
{
    if (sb_reserve (sb, n) != 0)
        return -1;
    memcpy (sb->data + sb->len, s, n);
    sb->len += n;
    sb->data[sb->len] = '\0';
    return 0;
}

static int
sb_putc (strbuf *sb, char c)
{
    if (sb_reserve (sb, 1) != 0)
        return -1;
    sb->data[sb->len++] = c;
    sb->data[sb->len] = '\0';
    return 0;
}

/* Matches Python json.dumps(..., ensure_ascii=True) byte-for-byte. */
static int
sb_append_json_str (strbuf *sb, const char *s)
{
    const unsigned char *p = (const unsigned char *) s;
    char esc[16];

    if (sb_putc (sb, '"') != 0)
        return -1;
    while (*p) {
        unsigned char c = *p;
        if (c == '"') {
            if (sb_append (sb, "\\\"", 2) != 0) return -1;
            p++;
        } else if (c == '\\') {
            if (sb_append (sb, "\\\\", 2) != 0) return -1;
            p++;
        } else if (c == '\b') {
            if (sb_append (sb, "\\b", 2) != 0) return -1;
            p++;
        } else if (c == '\f') {
            if (sb_append (sb, "\\f", 2) != 0) return -1;
            p++;
        } else if (c == '\n') {
            if (sb_append (sb, "\\n", 2) != 0) return -1;
            p++;
        } else if (c == '\r') {
            if (sb_append (sb, "\\r", 2) != 0) return -1;
            p++;
        } else if (c == '\t') {
            if (sb_append (sb, "\\t", 2) != 0) return -1;
            p++;
        } else if (c < 0x20) {
            snprintf (esc, sizeof (esc), "\\u%04x", (unsigned int) c);
            if (sb_append (sb, esc, 6) != 0) return -1;
            p++;
        } else if (c < 0x7f) {
            if (sb_putc (sb, (char) c) != 0) return -1;
            p++;
        } else {
            /* Decode UTF-8 sequence into Unicode scalar value. */
            uint32_t cp = 0;
            size_t adv = 1;
            if ((c & 0xE0) == 0xC0 && (p[1] & 0xC0) == 0x80) {
                cp = ((uint32_t) (c & 0x1F) << 6) | (uint32_t) (p[1] & 0x3F);
                adv = 2;
            } else if ((c & 0xF0) == 0xE0 && (p[1] & 0xC0) == 0x80 && (p[2] & 0xC0) == 0x80) {
                cp = ((uint32_t) (c & 0x0F) << 12)
                   | ((uint32_t) (p[1] & 0x3F) << 6)
                   | (uint32_t) (p[2] & 0x3F);
                adv = 3;
            } else if ((c & 0xF8) == 0xF0 && (p[1] & 0xC0) == 0x80
                       && (p[2] & 0xC0) == 0x80 && (p[3] & 0xC0) == 0x80) {
                cp = ((uint32_t) (c & 0x07) << 18)
                   | ((uint32_t) (p[1] & 0x3F) << 12)
                   | ((uint32_t) (p[2] & 0x3F) << 6)
                   | (uint32_t) (p[3] & 0x3F);
                adv = 4;
            } else {
                cp = (uint32_t) c;
                adv = 1;
            }
            if (cp <= 0xFFFFU) {
                snprintf (esc, sizeof (esc), "\\u%04x", (unsigned int) cp);
                if (sb_append (sb, esc, 6) != 0) return -1;
            } else {
                uint32_t u = cp - 0x10000U;
                uint32_t hi = 0xD800U + (u >> 10);
                uint32_t lo = 0xDC00U + (u & 0x3FFU);
                snprintf (esc, sizeof (esc), "\\u%04x\\u%04x", (unsigned int) hi, (unsigned int) lo);
                if (sb_append (sb, esc, 12) != 0) return -1;
            }
            p += adv;
        }
    }
    return sb_putc (sb, '"');
}

/* =========================================================================
 * Auxiliary filter + recursive directory_state matching bangtex_preamble.py
 * ========================================================================= */

static int
ascii_tolower (int c)
{
    if (c >= 'A' && c <= 'Z')
        return c + ('a' - 'A');
    return c;
}

static int
ends_with_ci (const char *str, size_t len, const char *suffix)
{
    size_t slen = strlen (suffix);
    size_t i;

    if (len < slen)
        return 0;
    for (i = 0; i < slen; i++) {
        if (ascii_tolower ((unsigned char) str[len - slen + i]) != (unsigned char) suffix[i])
            return 0;
    }
    return 1;
}

static int
is_auxiliary (const char *name)
{
    static const char *const exts[] = {
        ".aux", ".toc", ".out", ".idx", ".bbl", ".blg", ".bcf", ".lof", ".lot",
        ".nav", ".snm", ".ind", ".vrb", ".xdv", ".pdf", ".log", ".fls",
        ".ilg", ".fdb_latexmk", ".toe", ".synctex", ".dvi",
        ".glo", ".gls", ".glg", ".acn", ".acr", ".alg",
        NULL
    };
    static const char *const compounds[] = {
        ".run.xml", ".synctex.gz", ".synctex(busy)", NULL
    };
    size_t len = strlen (name);
    const char *dot;
    const char *p;
    int i;

    for (i = 0; compounds[i] != NULL; i++) {
        if (ends_with_ci (name, len, compounds[i]))
            return 1;
    }

    /* Match Python os.path.splitext: leading dots alone are not extensions. */
    p = name;
    while (*p == '.')
        p++;
    dot = strrchr (p, '.');
    if (dot == NULL)
        return 0;

    for (i = 0; exts[i] != NULL; i++) {
        const char *a = dot;
        const char *b = exts[i];
        while (*a && *b && ascii_tolower ((unsigned char) *a) == (unsigned char) *b) {
            a++;
            b++;
        }
        if (*a == '\0' && *b == '\0')
            return 1;
    }
    return 0;
}

typedef struct {
    char *path;
    char *link; /* NULL if not symlink */
} dir_entry;

typedef struct {
    dir_entry *items;
    size_t len;
    size_t cap;
} dir_entry_list;

typedef struct {
    dev_t dev;
    ino_t ino;
} dev_ino;

typedef struct {
    dev_ino *items;
    size_t len;
    size_t cap;
} ancestor_stack;

static int
dir_list_push (dir_entry_list *list, char *path, char *link)
{
    if (list->len == list->cap) {
        size_t ncap = list->cap ? list->cap * 2 : 128;
        dir_entry *p = (dir_entry *) realloc (list->items, ncap * sizeof (dir_entry));
        if (!p)
            return -1;
        list->items = p;
        list->cap = ncap;
    }
    list->items[list->len].path = path;
    list->items[list->len].link = link;
    list->len++;
    return 0;
}

static void
dir_list_free (dir_entry_list *list)
{
    size_t i;
    for (i = 0; i < list->len; i++) {
        free (list->items[i].path);
        free (list->items[i].link);
    }
    free (list->items);
    list->items = NULL;
    list->len = 0;
    list->cap = 0;
}

static char *
read_symlink_target (const char *path)
{
    size_t cap = 256;
    char *buf;
    ssize_t n;

    for (;;) {
        buf = (char *) malloc (cap);
        if (!buf)
            return NULL;
        n = readlink (path, buf, cap - 1);
        if (n < 0) {
            free (buf);
            return NULL;
        }
        if ((size_t) n < cap - 1) {
            buf[n] = '\0';
            return buf;
        }
        free (buf);
        cap *= 2;
    }
}

static int
visit_dir (const char *path, int recursive, ancestor_stack *anc, dir_entry_list *out)
{
    struct stat dir_st;
    DIR *dp;
    struct dirent *de;
    size_t i;
    size_t plen = strlen (path);
    int need_slash = (plen > 0 && path[plen - 1] != '/');

    if (stat (path, &dir_st) != 0 || !S_ISDIR (dir_st.st_mode))
        return -1;

    for (i = 0; i < anc->len; i++) {
        if (anc->items[i].dev == dir_st.st_dev && anc->items[i].ino == dir_st.st_ino)
            return -2; /* cycle in recursive search path */
    }
    if (anc->len == anc->cap) {
        size_t ncap = anc->cap ? anc->cap * 2 : 32;
        dev_ino *p = (dev_ino *) realloc (anc->items, ncap * sizeof (dev_ino));
        if (!p)
            return -1;
        anc->items = p;
        anc->cap = ncap;
    }
    anc->items[anc->len].dev = dir_st.st_dev;
    anc->items[anc->len].ino = dir_st.st_ino;
    anc->len++;

    dp = opendir (path);
    if (!dp) {
        anc->len--;
        return -1;
    }

    while ((de = readdir (dp)) != NULL) {
        const char *name = de->d_name;
        size_t nlen;
        char *child;
        struct stat st;
        int is_dir = 0;
        int is_lnk = 0;

        if (name[0] == '.' && (name[1] == '\0' || (name[1] == '.' && name[2] == '\0')))
            continue;

        nlen = strlen (name);
        child = (char *) malloc (plen + (size_t) need_slash + nlen + 1);
        if (!child) {
            closedir (dp);
            anc->len--;
            return -1;
        }
        memcpy (child, path, plen);
        if (need_slash)
            child[plen] = '/';
        memcpy (child + plen + (size_t) need_slash, name, nlen + 1);

        /* Match Python os.scandir: is_dir() follows symlinks, is_symlink() does not. */
#ifdef _DIRENT_HAVE_D_TYPE
        if (de->d_type == DT_DIR) {
            is_dir = 1;
        } else if (de->d_type == DT_LNK) {
            is_lnk = 1;
            if (stat (child, &st) == 0 && S_ISDIR (st.st_mode))
                is_dir = 1;
        } else if (de->d_type == DT_UNKNOWN) {
            struct stat lst;
            if (lstat (child, &lst) == 0 && S_ISLNK (lst.st_mode))
                is_lnk = 1;
            if (stat (child, &st) == 0 && S_ISDIR (st.st_mode))
                is_dir = 1;
        }
#else
        {
            struct stat lst;
            if (lstat (child, &lst) == 0 && S_ISLNK (lst.st_mode))
                is_lnk = 1;
            if (stat (child, &st) == 0 && S_ISDIR (st.st_mode))
                is_dir = 1;
        }
#endif

        if (is_dir) {
            if (recursive) {
                int rc = visit_dir (child, 1, anc, out);
                free (child);
                if (rc != 0) {
                    closedir (dp);
                    anc->len--;
                    return rc;
                }
            } else {
                free (child);
            }
        } else if (!is_auxiliary (name)) {
            char *target = NULL;
            if (is_lnk) {
                target = read_symlink_target (child);
                if (!target) {
                    free (child);
                    closedir (dp);
                    anc->len--;
                    return -1;
                }
            }
            if (dir_list_push (out, child, target) != 0) {
                free (child);
                free (target);
                closedir (dp);
                anc->len--;
                return -1;
            }
        } else {
            free (child);
        }
    }

    closedir (dp);
    anc->len--;
    return 0;
}

static int
cmp_dir_entry (const void *a, const void *b)
{
    const dir_entry *ea = (const dir_entry *) a;
    const dir_entry *eb = (const dir_entry *) b;
    int r = strcmp (ea->path, eb->path);
    if (r != 0)
        return r;
    if (ea->link == NULL && eb->link == NULL)
        return 0;
    if (ea->link == NULL)
        return -1;
    if (eb->link == NULL)
        return 1;
    return strcmp (ea->link, eb->link);
}

typedef struct {
    char *path;
    int recursive;
} search_root;

static int
compute_directory_state (const search_root *roots, size_t nroots, char out_hex[65])
{
    dir_entry_list list;
    ancestor_stack anc;
    strbuf sb;
    sha256_ctx ctx;
    size_t i;

    memset (&list, 0, sizeof (list));
    memset (&anc, 0, sizeof (anc));
    memset (&sb, 0, sizeof (sb));

    for (i = 0; i < nroots; i++) {
        struct stat st;
        if (stat (roots[i].path, &st) == 0 && S_ISDIR (st.st_mode)) {
            int rc = visit_dir (roots[i].path, roots[i].recursive, &anc, &list);
            if (rc != 0) {
                free (anc.items);
                dir_list_free (&list);
                return rc;
            }
        }
    }
    free (anc.items);

    if (list.len > 1)
        qsort (list.items, list.len, sizeof (dir_entry), cmp_dir_entry);

    if (sb_putc (&sb, '[') != 0) {
        dir_list_free (&list);
        free (sb.data);
        return -1;
    }
    for (i = 0; i < list.len; i++) {
        if (i > 0 && sb_append (&sb, ", ", 2) != 0) goto oom;
        if (sb_putc (&sb, '[') != 0) goto oom;
        if (sb_append_json_str (&sb, list.items[i].path) != 0) goto oom;
        if (sb_append (&sb, ", ", 2) != 0) goto oom;
        if (list.items[i].link != NULL) {
            if (sb_append_json_str (&sb, list.items[i].link) != 0) goto oom;
        } else {
            if (sb_append (&sb, "null", 4) != 0) goto oom;
        }
        if (sb_putc (&sb, ']') != 0) goto oom;
    }
    if (sb_putc (&sb, ']') != 0) goto oom;

    sha256_init (&ctx);
    sha256_update (&ctx, sb.data, sb.len);
    sha256_final_hex (&ctx, out_hex);

    dir_list_free (&list);
    free (sb.data);
    return 0;

oom:
    dir_list_free (&list);
    free (sb.data);
    return -1;
}

/* =========================================================================
 * Direct libfontconfig verification matching fc-list + fc-conflist
 * ========================================================================= */

typedef struct {
    char *path;
    char sha256[65];
} config_digest;

typedef struct {
    char fonts_sha256[65];
    config_digest *configs;
    size_t nconfigs;
} fc_state_result;

static void
fc_state_free (fc_state_result *res)
{
    size_t i;
    for (i = 0; i < res->nconfigs; i++)
        free (res->configs[i].path);
    free (res->configs);
    res->configs = NULL;
    res->nconfigs = 0;
}

static int
cmp_cstr (const void *a, const void *b)
{
    const char *const *sa = (const char *const *) a;
    const char *const *sb = (const char *const *) b;
    return strcmp (*sa, *sb);
}

static int
collect_font_state (fc_state_result *out)
{
    FcConfig *cfg;
    FcConfigFileInfoIter iter;
    FcPattern *pat = NULL;
    FcObjectSet *os = NULL;
    FcFontSet *fs = NULL;
    char **lines = NULL;
    size_t nlines = 0;
    size_t cap_cfg = 0;
    sha256_ctx ctx;
    size_t i;
    int rc = -1;

    memset (out, 0, sizeof (*out));

    cfg = FcInitLoadConfigAndFonts ();
    if (!cfg)
        return -1;

    /* 1. Enumerate enabled config files (matches fc-conflist "+ " lines). */
    FcConfigFileInfoIterInit (cfg, &iter);
    do {
        FcChar8 *name = NULL;
        FcChar8 *desc = NULL;
        FcBool enabled = FcFalse;
        if (FcConfigFileInfoIterGet (cfg, &iter, &name, &desc, &enabled)) {
            if (enabled && name != NULL) {
                char hex[65];
                if (sha256_file ((const char *) name, 0, hex) != 0) {
                    FcStrFree (name);
                    if (desc) FcStrFree (desc);
                    goto cleanup;
                }
                if (out->nconfigs == cap_cfg) {
                    size_t ncap = cap_cfg ? cap_cfg * 2 : 128;
                    config_digest *p = (config_digest *) realloc (
                        out->configs, ncap * sizeof (config_digest));
                    if (!p) {
                        FcStrFree (name);
                        if (desc) FcStrFree (desc);
                        goto cleanup;
                    }
                    out->configs = p;
                    cap_cfg = ncap;
                }
                out->configs[out->nconfigs].path = strdup ((const char *) name);
                if (!out->configs[out->nconfigs].path) {
                    FcStrFree (name);
                    if (desc) FcStrFree (desc);
                    goto cleanup;
                }
                memcpy (out->configs[out->nconfigs].sha256, hex, 65);
                out->nconfigs++;
            }
            if (name) FcStrFree (name);
            if (desc) FcStrFree (desc);
        }
    } while (FcConfigFileInfoIterNext (cfg, &iter));

    if (out->nconfigs == 0)
        goto cleanup;

    /* 2. Enumerate fonts formatted identically to fc-list --format=... */
    pat = FcPatternCreate ();
    os = FcObjectSetBuild (FC_FILE, FC_INDEX, FC_FAMILY, FC_STYLE, (char *) NULL);
    if (!pat || !os)
        goto cleanup;

    fs = FcFontList (cfg, pat, os);
    if (!fs || fs->nfont <= 0)
        goto cleanup;

    {
        size_t cap_lines = (size_t) fs->nfont + 16;
        lines = (char **) calloc (cap_lines, sizeof (char *));
        if (!lines)
            goto cleanup;

        /* Mirror Python's bytes.splitlines() + sorted(line + b"\n"). */
        for (i = 0; i < (size_t) fs->nfont; i++) {
            FcChar8 *fmt = FcPatternFormat (
                fs->fonts[i], (const FcChar8 *) "%{file}:%{index}:%{family}:%{style}\n");
            const char *cur;
            if (!fmt)
                goto cleanup;
            cur = (const char *) fmt;
            while (*cur != '\0') {
                const char *eol = cur;
                size_t seg_len;
                char *seg;
                while (*eol != '\0' && *eol != '\n' && *eol != '\r')
                    eol++;
                seg_len = (size_t) (eol - cur);
                if (nlines == cap_lines) {
                    size_t ncap = cap_lines * 2;
                    char **np = (char **) realloc (lines, ncap * sizeof (char *));
                    if (!np) {
                        FcStrFree (fmt);
                        goto cleanup;
                    }
                    lines = np;
                    cap_lines = ncap;
                }
                seg = (char *) malloc (seg_len + 2);
                if (!seg) {
                    FcStrFree (fmt);
                    goto cleanup;
                }
                memcpy (seg, cur, seg_len);
                seg[seg_len] = '\n';
                seg[seg_len + 1] = '\0';
                lines[nlines++] = seg;
                if (*eol == '\r' && eol[1] == '\n')
                    cur = eol + 2;
                else if (*eol == '\n' || *eol == '\r')
                    cur = eol + 1;
                else
                    cur = eol;
            }
            FcStrFree (fmt);
        }
    }

    if (nlines > 1)
        qsort (lines, nlines, sizeof (char *), cmp_cstr);

    sha256_init (&ctx);
    for (i = 0; i < nlines; i++)
        sha256_update (&ctx, lines[i], strlen (lines[i]));
    sha256_final_hex (&ctx, out->fonts_sha256);
    rc = 0;

cleanup:
    if (lines) {
        for (i = 0; i < nlines; i++)
            free (lines[i]);
        free (lines);
    }
    if (fs) FcFontSetDestroy (fs);
    if (os) FcObjectSetDestroy (os);
    if (pat) FcPatternDestroy (pat);
    FcConfigDestroy (cfg);
    if (rc != 0)
        fc_state_free (out);
    return rc;
}

/* =========================================================================
 * NUL-delimited stdin reader
 * ========================================================================= */

static int
read_stdin_all (char **out_buf, size_t *out_len)
{
    size_t cap = 4096;
    size_t len = 0;
    char *buf = (char *) malloc (cap);
    ssize_t n;

    if (!buf)
        return -1;
    for (;;) {
        if (len + 4096 > cap) {
            char *p;
            cap *= 2;
            p = (char *) realloc (buf, cap);
            if (!p) {
                free (buf);
                return -1;
            }
            buf = p;
        }
        n = read (STDIN_FILENO, buf + len, cap - len);
        if (n > 0) {
            len += (size_t) n;
        } else if (n == 0) {
            break;
        } else if (errno != EINTR) {
            free (buf);
            return -1;
        }
    }
    *out_buf = buf;
    *out_len = len;
    return 0;
}

static const char *
next_tok (const char *buf, size_t len, size_t *pos)
{
    const char *start;
    const char *nul;

    if (*pos >= len)
        return NULL;
    start = buf + *pos;
    nul = (const char *) memchr (start, '\0', len - *pos);
    if (!nul)
        return NULL;
    *pos = (size_t) (nul - buf) + 1;
    return start;
}

/* =========================================================================
 * Parallel verify-cache and hash-files workers
 * ========================================================================= */

typedef struct {
    const char *path;
    const char *expected;
    int forbid_symlink;
} file_check_item;

typedef struct {
    const file_check_item *files;
    size_t nfiles;
    const char *const *missing;
    size_t nmissing;
    const search_root *roots;
    size_t nroots;
    const char *expected_names;

    pthread_mutex_t mu;
    size_t next_file;
    int dir_claimed;
    int missing_claimed;
    int failed;
    char reason[256];
} verify_pool;

static void
pool_fail (verify_pool *pool, const char *msg, const char *detail)
{
    pthread_mutex_lock (&pool->mu);
    if (!pool->failed) {
        pool->failed = 1;
        if (detail)
            snprintf (pool->reason, sizeof (pool->reason), "%s: %s", msg, detail);
        else
            snprintf (pool->reason, sizeof (pool->reason), "%s", msg);
    }
    pthread_mutex_unlock (&pool->mu);
}

static void *
verify_worker_main (void *arg)
{
    verify_pool *pool = (verify_pool *) arg;

    for (;;) {
        size_t idx = (size_t) -1;
        int do_missing = 0;
        int do_dir = 0;

        pthread_mutex_lock (&pool->mu);
        if (pool->failed) {
            pthread_mutex_unlock (&pool->mu);
            break;
        }
        if (pool->next_file < pool->nfiles) {
            idx = pool->next_file++;
        } else if (!pool->missing_claimed) {
            pool->missing_claimed = 1;
            do_missing = 1;
        } else if (!pool->dir_claimed) {
            pool->dir_claimed = 1;
            do_dir = 1;
        } else {
            pthread_mutex_unlock (&pool->mu);
            break;
        }
        pthread_mutex_unlock (&pool->mu);

        if (idx != (size_t) -1) {
            char hex[65];
            const file_check_item *it = &pool->files[idx];
            if (sha256_file (it->path, it->forbid_symlink, hex) != 0) {
                pool_fail (pool, "cannot read file", it->path);
                break;
            }
            if (strcmp (hex, it->expected) != 0) {
                pool_fail (pool, "digest mismatch", it->path);
                break;
            }
        } else if (do_missing) {
            size_t i;
            for (i = 0; i < pool->nmissing; i++) {
                struct stat st;
                if (lstat (pool->missing[i], &st) == 0 || (errno != ENOENT && errno != ENOTDIR)) {
                    pool_fail (pool, "missing path exists", pool->missing[i]);
                    break;
                }
            }
        } else if (do_dir && pool->expected_names != NULL) {
            char hex[65];
            int rc = compute_directory_state (pool->roots, pool->nroots, hex);
            if (rc != 0) {
                pool_fail (pool, rc == -2 ? "cycle in search path" : "directory walk failed", NULL);
                break;
            }
            if (strcmp (hex, pool->expected_names) != 0) {
                pool_fail (pool, "directory state mismatch", NULL);
                break;
            }
        }
    }
    return NULL;
}

static int
available_cpus (void)
{
    cpu_set_t set;
    CPU_ZERO (&set);
    if (sched_getaffinity (0, sizeof (set), &set) == 0) {
        int c = CPU_COUNT (&set);
        if (c > 0)
            return c;
    }
    return 1;
}

/* =========================================================================
 * Subcommand implementations
 * ========================================================================= */

static int
cmd_font_state (void)
{
    fc_state_result fc;
    strbuf sb;
    size_t i;

    if (collect_font_state (&fc) != 0) {
        fprintf (stderr, "bangtex-preamble-check: cannot verify Fontconfig state\n");
        return 1;
    }

    memset (&sb, 0, sizeof (sb));
    if (sb_append (&sb, "{\"fonts\":", 9) != 0
        || sb_append_json_str (&sb, fc.fonts_sha256) != 0
        || sb_append (&sb, ",\"configs\":[", 12) != 0) {
        fc_state_free (&fc);
        free (sb.data);
        return 1;
    }
    for (i = 0; i < fc.nconfigs; i++) {
        if (i > 0 && sb_putc (&sb, ',') != 0) break;
        if (sb_putc (&sb, '[') != 0
            || sb_append_json_str (&sb, fc.configs[i].path) != 0
            || sb_putc (&sb, ',') != 0
            || sb_append_json_str (&sb, fc.configs[i].sha256) != 0
            || sb_putc (&sb, ']') != 0) {
            fc_state_free (&fc);
            free (sb.data);
            return 1;
        }
    }
    if (sb_append (&sb, "]}\n", 3) != 0) {
        fc_state_free (&fc);
        free (sb.data);
        return 1;
    }

    fwrite (sb.data, 1, sb.len, stdout);
    free (sb.data);
    fc_state_free (&fc);
    return 0;
}

static int
cmd_dir_state (void)
{
    char *raw = NULL;
    size_t raw_len = 0;
    size_t pos = 0;
    search_root *roots = NULL;
    size_t nroots = 0, cap_roots = 0;
    const char *tag;
    char hex[65];
    int rc;

    if (read_stdin_all (&raw, &raw_len) != 0)
        return 1;

    while ((tag = next_tok (raw, raw_len, &pos)) != NULL) {
        if (strcmp (tag, "E") == 0)
            break;
        if (strcmp (tag, "D") == 0) {
            const char *rec = next_tok (raw, raw_len, &pos);
            const char *path = next_tok (raw, raw_len, &pos);
            if (!rec || !path) {
                free (roots);
                free (raw);
                return 1;
            }
            if (nroots == cap_roots) {
                size_t ncap = cap_roots ? cap_roots * 2 : 16;
                search_root *p = (search_root *) realloc (roots, ncap * sizeof (search_root));
                if (!p) {
                    free (roots);
                    free (raw);
                    return 1;
                }
                roots = p;
                cap_roots = ncap;
            }
            roots[nroots].path = (char *) path;
            roots[nroots].recursive = (rec[0] == '1');
            nroots++;
        } else {
            free (roots);
            free (raw);
            return 1;
        }
    }

    rc = compute_directory_state (roots, nroots, hex);
    free (roots);
    free (raw);
    if (rc != 0) {
        fprintf (stderr, "bangtex-preamble-check: %s\n",
                 rc == -2 ? "cycle in a recursive search path" : "directory state failed");
        return 1;
    }
    printf ("%s\n", hex);
    return 0;
}

typedef struct {
    const char *const *paths;
    char (*digests)[65];
    size_t count;
    pthread_mutex_t mu;
    size_t next;
    int failed;
} hash_pool;

static void *
hash_worker_main (void *arg)
{
    hash_pool *hp = (hash_pool *) arg;

    for (;;) {
        size_t idx;
        pthread_mutex_lock (&hp->mu);
        if (hp->failed || hp->next >= hp->count) {
            pthread_mutex_unlock (&hp->mu);
            break;
        }
        idx = hp->next++;
        pthread_mutex_unlock (&hp->mu);

        if (sha256_file (hp->paths[idx], 0, hp->digests[idx]) != 0) {
            pthread_mutex_lock (&hp->mu);
            hp->failed = 1;
            pthread_mutex_unlock (&hp->mu);
            break;
        }
    }
    return NULL;
}

static int
cmd_hash_files (void)
{
    char *raw = NULL;
    size_t raw_len = 0;
    size_t pos = 0;
    const char **paths = NULL;
    size_t count = 0, cap = 0;
    const char *tok;
    char (*digests)[65] = NULL;
    hash_pool hp;
    int ncpus, nthreads, t;
    pthread_t threads[4];
    size_t i;

    if (read_stdin_all (&raw, &raw_len) != 0)
        return 1;
    while ((tok = next_tok (raw, raw_len, &pos)) != NULL) {
        if (count == cap) {
            size_t ncap = cap ? cap * 2 : 64;
            const char **p = (const char **) realloc (paths, ncap * sizeof (const char *));
            if (!p) {
                free (paths);
                free (raw);
                return 1;
            }
            paths = p;
            cap = ncap;
        }
        paths[count++] = tok;
    }

    if (count == 0) {
        free (paths);
        free (raw);
        return 0;
    }

    digests = (char (*)[65]) calloc (count, 65);
    if (!digests) {
        free (paths);
        free (raw);
        return 1;
    }

    hp.paths = paths;
    hp.digests = digests;
    hp.count = count;
    hp.next = 0;
    hp.failed = 0;
    pthread_mutex_init (&hp.mu, NULL);

    ncpus = available_cpus ();
    nthreads = (ncpus > 1 && count > 1) ? (ncpus > 4 ? 4 : ncpus) : 1;
    for (t = 1; t < nthreads; t++)
        pthread_create (&threads[t], NULL, hash_worker_main, &hp);
    hash_worker_main (&hp);
    for (t = 1; t < nthreads; t++)
        pthread_join (threads[t], NULL);
    pthread_mutex_destroy (&hp.mu);

    if (hp.failed) {
        free (digests);
        free (paths);
        free (raw);
        return 1;
    }

    for (i = 0; i < count; i++) {
        fwrite (digests[i], 1, 64, stdout);
        fputc ('\0', stdout);
    }
    free (digests);
    free (paths);
    free (raw);
    return 0;
}

static int
cmd_verify_cache (void)
{
    char *raw = NULL;
    size_t raw_len = 0;
    size_t pos = 0;
    file_check_item *files = NULL;
    size_t nfiles = 0, cap_files = 0;
    const char **missing = NULL;
    size_t nmissing = 0, cap_missing = 0;
    search_root *roots = NULL;
    size_t nroots = 0, cap_roots = 0;
    const char **cfg_paths = NULL;
    const char **cfg_hashes = NULL;
    size_t ncfgs = 0, cap_cfgs = 0;
    const char *expected_names = NULL;
    const char *expected_fonts = NULL;
    const char *tag;
    int saw_end = 0;
    int ncpus, nworkers, t;
    pthread_t workers[3];
    verify_pool pool;
    fc_state_result fc;
    int fc_rc = -1;
    int ok = 1;
    size_t i;

    if (read_stdin_all (&raw, &raw_len) != 0)
        return 1;

    while ((tag = next_tok (raw, raw_len, &pos)) != NULL) {
        if (strcmp (tag, "E") == 0) {
            saw_end = 1;
            break;
        } else if (strcmp (tag, "F") == 0 || strcmp (tag, "R") == 0) {
            const char *path = next_tok (raw, raw_len, &pos);
            const char *hex = next_tok (raw, raw_len, &pos);
            if (!path || !hex) goto bad_input;
            if (nfiles == cap_files) {
                size_t ncap = cap_files ? cap_files * 2 : 128;
                file_check_item *p = (file_check_item *) realloc (
                    files, ncap * sizeof (file_check_item));
                if (!p) goto bad_input;
                files = p;
                cap_files = ncap;
            }
            files[nfiles].path = path;
            files[nfiles].expected = hex;
            files[nfiles].forbid_symlink = (tag[0] == 'R');
            nfiles++;
        } else if (strcmp (tag, "M") == 0) {
            const char *path = next_tok (raw, raw_len, &pos);
            if (!path) goto bad_input;
            if (nmissing == cap_missing) {
                size_t ncap = cap_missing ? cap_missing * 2 : 16;
                const char **p = (const char **) realloc (missing, ncap * sizeof (const char *));
                if (!p) goto bad_input;
                missing = p;
                cap_missing = ncap;
            }
            missing[nmissing++] = path;
        } else if (strcmp (tag, "D") == 0) {
            const char *rec = next_tok (raw, raw_len, &pos);
            const char *path = next_tok (raw, raw_len, &pos);
            if (!rec || !path) goto bad_input;
            if (nroots == cap_roots) {
                size_t ncap = cap_roots ? cap_roots * 2 : 16;
                search_root *p = (search_root *) realloc (roots, ncap * sizeof (search_root));
                if (!p) goto bad_input;
                roots = p;
                cap_roots = ncap;
            }
            roots[nroots].path = (char *) path;
            roots[nroots].recursive = (rec[0] == '1');
            nroots++;
        } else if (strcmp (tag, "N") == 0) {
            expected_names = next_tok (raw, raw_len, &pos);
            if (!expected_names) goto bad_input;
        } else if (strcmp (tag, "C") == 0) {
            expected_fonts = next_tok (raw, raw_len, &pos);
            if (!expected_fonts) goto bad_input;
        } else if (strcmp (tag, "G") == 0) {
            const char *path = next_tok (raw, raw_len, &pos);
            const char *hex = next_tok (raw, raw_len, &pos);
            if (!path || !hex) goto bad_input;
            if (ncfgs == cap_cfgs) {
                size_t ncap = cap_cfgs ? cap_cfgs * 2 : 128;
                const char **pp = (const char **) realloc (cfg_paths, ncap * sizeof (const char *));
                const char **hh = (const char **) realloc (cfg_hashes, ncap * sizeof (const char *));
                if (!pp || !hh) {
                    if (pp) cfg_paths = pp;
                    if (hh) cfg_hashes = hh;
                    goto bad_input;
                }
                cfg_paths = pp;
                cfg_hashes = hh;
                cap_cfgs = ncap;
            }
            cfg_paths[ncfgs] = path;
            cfg_hashes[ncfgs] = hex;
            ncfgs++;
        } else {
            goto bad_input;
        }
    }

    if (!saw_end || !expected_fonts || ncfgs == 0)
        goto bad_input;

    memset (&pool, 0, sizeof (pool));
    pool.files = files;
    pool.nfiles = nfiles;
    pool.missing = missing;
    pool.nmissing = nmissing;
    pool.roots = roots;
    pool.nroots = nroots;
    pool.expected_names = expected_names;
    pthread_mutex_init (&pool.mu, NULL);

    /* Overlap libfontconfig on main thread with parallel SHA-NI + dir walk. */
    ncpus = available_cpus ();
    nworkers = (ncpus > 1) ? (ncpus - 1) : 0;
    if (nworkers > 3)
        nworkers = 3;

    for (t = 0; t < nworkers; t++) {
        if (pthread_create (&workers[t], NULL, verify_worker_main, &pool) != 0) {
            nworkers = t;
            break;
        }
    }

    fc_rc = collect_font_state (&fc);

    /* If main thread finishes Fontconfig first (or single-core), help drain pool. */
    verify_worker_main (&pool);

    for (t = 0; t < nworkers; t++)
        pthread_join (workers[t], NULL);
    pthread_mutex_destroy (&pool.mu);

    if (fc_rc != 0) {
        fprintf (stderr, "bangtex-preamble-check: fontconfig query failed\n");
        ok = 0;
    } else if (strcmp (fc.fonts_sha256, expected_fonts) != 0) {
        fprintf (stderr, "bangtex-preamble-check: font inventory mismatch\n");
        ok = 0;
    } else if (fc.nconfigs != ncfgs) {
        fprintf (stderr, "bangtex-preamble-check: fontconfig file count mismatch\n");
        ok = 0;
    } else {
        for (i = 0; i < ncfgs; i++) {
            if (strcmp (fc.configs[i].path, cfg_paths[i]) != 0
                || strcmp (fc.configs[i].sha256, cfg_hashes[i]) != 0) {
                fprintf (stderr, "bangtex-preamble-check: fontconfig mismatch: %s\n",
                         fc.configs[i].path);
                ok = 0;
                break;
            }
        }
    }

    if (ok && pool.failed) {
        fprintf (stderr, "bangtex-preamble-check: %s\n", pool.reason);
        ok = 0;
    }

    if (fc_rc == 0)
        fc_state_free (&fc);
    free (files);
    free (missing);
    free (roots);
    free (cfg_paths);
    free (cfg_hashes);
    free (raw);

    if (ok) {
        fputs ("OK\n", stdout);
        return 0;
    }
    return 1;

bad_input:
    fprintf (stderr, "bangtex-preamble-check: invalid verify-cache manifest\n");
    free (files);
    free (missing);
    free (roots);
    free (cfg_paths);
    free (cfg_hashes);
    free (raw);
    return 2;
}

int
main (int argc, char **argv)
{
    sha256_init_cpu ();

    if (argc != 2) {
        fprintf (stderr, "usage: %s <font-state|verify-cache|hash-files|dir-state>\n", argv[0]);
        return 2;
    }

    if (strcmp (argv[1], "font-state") == 0)
        return cmd_font_state ();
    if (strcmp (argv[1], "verify-cache") == 0)
        return cmd_verify_cache ();
    if (strcmp (argv[1], "hash-files") == 0)
        return cmd_hash_files ();
    if (strcmp (argv[1], "dir-state") == 0)
        return cmd_dir_state ();

    fprintf (stderr, "bangtex-preamble-check: unknown subcommand: %s\n", argv[1]);
    return 2;
}

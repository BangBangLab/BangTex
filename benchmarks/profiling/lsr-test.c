/* GNU ld fault injection for the optional ls-R construction scratch space. */
#include <kpathsea/config.h>
#include <kpathsea/cnf.h>
#include <kpathsea/db.h>
#include <kpathsea/progname.h>
#include <kpathsea/hash.h>
#include <assert.h>

static int attempts, fail;
extern void *__real_calloc (size_t, size_t);

void *
__wrap_calloc (size_t n, size_t size)
{
  if (n == DB_HASH_SIZE && size == sizeof (hash_element_type *)) {
    attempts++;
    if (fail)
      return NULL;
  }
  return __real_calloc (n, size);
}

/* Check every bucket and every link against the original insert routine.
   Include the block boundaries, a non-ASCII suffix after several complete
   blocks, the worst ASCII byte, and a table larger than the fast limit.  */
static void
check_buckets (unsigned size)
{
  hash_table_type reference = hash_create (size);
  hash_table_type test = hash_create (size);
  union hash_db_block *blocks = NULL;
  hash_element_type **tails = calloc (size, sizeof (*tails));
  unsigned i, j, seed = 12345;
  char key[1025];

  assert (tails);
  for (i = 0; i < 1025; i++) {
    for (j = 0; j < i; j++) {
      seed = 1664525U * seed + 1013904223U;
      key[j] = i % 3 == 0 ? 127 : 1 + ((seed >> 16) % 127);
    }
    if (i % 3 == 2)
      key[i - 1] = (char) (128 + i % 128);
    key[i] = 0;
    hash_insert_normalized (&reference, xstrdup (key), "directory");
    hash_insert_db (&test, tails, key, i, "directory", &blocks);
  }
  for (i = 0; i < size; i++) {
    hash_element_type *a = reference.buckets[i], *b = test.buckets[i];
    while (a) {
      hash_element_type *next = a->next;
      assert (b && STREQ (a->key, b->key) && STREQ (a->value, b->value));
      if (!next)
        assert (tails[i] == b);
      free ((void *) a->key);
      free (a);
      a = next;
      b = b->next;
    }
    assert (!b);
  }
  hash_release_db (blocks);
  free (reference.buckets);
  free (test.buckets);
  free (tails);
}

static void
check_line (hash_table_type db, const_string key)
{
  const_string *hits = hash_lookup (db, key);
  assert (hits && hits[0] && !hits[1] && STREQ (hits[0], "a/lines/"));
  free (hits);
}

int
main (int argc, char **argv)
{
  const_string *hits;
  char *long_name;
  char lane[32];
  int i;
  kpathsea kpse = kpathsea_new ();
  assert (argc == 2 && !kpse->fast_lsr);
  kpse->fast_lsr = !STREQ (argv[1], "off");
  fail = STREQ (argv[1], "fail");
  kpathsea_set_program_name (kpse, argv[0], "test");
  /* The first configuration lookup itself initializes the database. */
  kpathsea_cnf_get (kpse, "TEXMFDBS");
  assert (attempts == (kpse->fast_lsr ? 1 : 0));
  /* 'ac' and 'ba' have equal 2*a+b hashes, but distinct values. */
  kpathsea_db_insert (kpse, "generated/ac.tex");
  hits = hash_lookup (kpse->db, "ac.tex");
  assert (hits && hits[0] && hits[1] && hits[2] && !hits[3]);
  assert (STREQ (hits[0], "a/first/") && STREQ (hits[1], "b/last/"));
  assert (STREQ (hits[2], "generated/"));
  free (hits);
  hits = hash_lookup (kpse->db, "ba.tex");
  assert (hits && hits[0] && !hits[1] && STREQ (hits[0], "a/middle/"));
  free (hits);
  assert (!hash_lookup (kpse->db, "AC.tex"));
  assert (!hash_lookup (kpse->db, "ignored.tex"));
  for (i = 0; i < 32; ++i) {
    sprintf (lane, "lane-%d.tex", i);
    check_line (kpse->db, lane);
  }
  check_line (kpse->db, "split.tex");
  check_line (kpse->db, "\346\226\207\346\241\243.tex");
  check_line (kpse->db, "visible");
  assert (!hash_lookup (kpse->db, "hidden"));
  check_line (kpse->db, "boundary.tex");
  check_line (kpse->db, "last.tex");
  long_name = xmalloc (70001);
  memset (long_name, 'x', 70000);
  long_name[70000] = 0;
  check_line (kpse->db, long_name);
  free (long_name);
  /* Remove a bulk-loaded node and a dynamically inserted collision.
     The remaining directory in the same bucket must still be live.  */
  hash_remove (&kpse->db, "ac.tex", "a/first/");
  hash_remove (&kpse->db, "ac.tex", "generated/");
  hits = hash_lookup (kpse->db, "ac.tex");
  assert (hits && hits[0] && !hits[1] && STREQ (hits[0], "b/last/"));
  free (hits);
  check_line (kpse->db, "boundary.tex");
  assert ((kpse->db_blocks != NULL) == (kpse->fast_lsr && !fail));
  if (kpse->fast_lsr && !fail) {
    check_buckets (1);
    check_buckets (DB_HASH_SIZE);
    check_buckets (65536);
    check_buckets (65537);
  }
  kpathsea_finish (kpse);
  return 0;
}

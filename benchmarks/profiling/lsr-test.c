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

int
main (int argc, char **argv)
{
  const_string *hits;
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
  return 0;
}

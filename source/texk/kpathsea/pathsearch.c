/* pathsearch.c: look up a filename in a path.

   Copyright 1993, 1994, 1995, 1997, 2007, 2009-2012 Karl Berry.
   Copyright 1997-2005 Olaf Weber.

   This library is free software; you can redistribute it and/or
   modify it under the terms of the GNU Lesser General Public
   License as published by the Free Software Foundation; either
   version 2.1 of the License, or (at your option) any later version.

   This library is distributed in the hope that it will be useful,
   but WITHOUT ANY WARRANTY; without even the implied warranty of
   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
   Lesser General Public License for more details.

   You should have received a copy of the GNU Lesser General Public License
   along with this library; if not, see <http://www.gnu.org/licenses/>.  */

#include <kpathsea/config.h>
#include <kpathsea/c-pathch.h>
#include <kpathsea/c-fopen.h>
#include <kpathsea/c-dir.h>
#include <kpathsea/c-errno.h>
#include <kpathsea/c-stat.h>
#include <kpathsea/absolute.h>
#include <kpathsea/expand.h>
#include <kpathsea/db.h>
#include <kpathsea/pathsearch.h>
#include <kpathsea/readable.h>
#include <kpathsea/str-list.h>
#include <kpathsea/str-llist.h>
#include <kpathsea/variable.h>

#include <time.h> /* for `time' */

#ifdef __DJGPP__
#include <sys/stat.h>   /* for stat bits */
#endif

#ifdef WIN32
#undef fputs
#undef puts
#define fputs win32_fputs
#define puts  win32_puts
#endif

/* The very first search is for texmf.cnf, called when someone tries to
   initialize the TFM path or whatever.  init_path calls kpse_cnf_get
   which calls kpse_all_path_search to find all the texmf.cnf's.  We
   need to do various special things in this case, since we obviously
   don't yet have the configuration files when we're searching for the
   configuration files.  */



/* This function is called after every search (except the first, since
   we definitely want to allow enabling the logging in texmf.cnf) to
   record the filename(s) found in $TEXMFLOG.  */

static void
log_search (kpathsea kpse, str_list_type filenames)
{

  if (kpse->log_opened == false) {
    /* Get name from either envvar or config file.  */
      string log_name = kpathsea_var_value (kpse, "TEXMFLOG");
    kpse->log_opened = true;
    if (log_name) {
      kpse->log_file = fopen (log_name, FOPEN_A_MODE);
      if (!kpse->log_file)
        perror (log_name);
      free (log_name);
    }
  }

  if (
#ifdef KPSE_DEBUG
      KPATHSEA_DEBUG_P (KPSE_DEBUG_SEARCH) ||
#endif /* KPSE_DEBUG */
      kpse->log_file) {
    unsigned e;

    /* FILENAMES should never be null, but safety doesn't hurt.  */
    for (e = 0; e < STR_LIST_LENGTH (filenames) && STR_LIST_ELT (filenames, e);
         e++) {
      string filename = STR_LIST_ELT (filenames, e);

      /* Only record absolute filenames, for privacy.  */
      if (kpse->log_file && kpathsea_absolute_p (kpse, filename, false))
        fprintf (kpse->log_file, "%lu %s\n", (long unsigned) time (NULL),
                 filename);

#ifdef KPSE_DEBUG
      /* And show them online, if debugging.  We've already started
         the debugging line in `search', where this is called, so
         just print the filename here, don't use DEBUGF.  */
      if (KPATHSEA_DEBUG_P (KPSE_DEBUG_SEARCH)) {
        putc (' ', stderr);
        fputs (filename, stderr);
      }
#endif /* KPSE_DEBUG */
    }
  }
}

/* BangTex: Unix texmf_casefold_search support matching TeX Live Kpathsea.
   Only folds the final filename component (never parent directories), and
   only as a fallback when exact-case lookup fails on disk.  */

#if !defined (WIN32) && !defined (MONOCASE_FILENAMES)
static unsigned char
ascii_tolower (unsigned char c)
{
  return (c >= 'A' && c <= 'Z') ? (unsigned char) (c + ('a' - 'A')) : c;
}

static boolean
ascii_strcaseeq (const_string s1, const_string s2)
{
  while (*s1 && *s2) {
    if (ascii_tolower ((unsigned char) *s1)
        != ascii_tolower ((unsigned char) *s2))
      return false;
    s1++;
    s2++;
  }
  return *s1 == *s2;
}

/* Return true when texmf_casefold_search is enabled in texmf.cnf or the
   environment.  Do not cache until texmf.cnf has been loaded.  */
static boolean
casefold_search_p (kpathsea kpse)
{
  if (!kpse->followup_search || kpse->doing_cnf_init)
    return false;

  if (kpse->casefold_search == 0) {
    string val = kpathsea_var_value (kpse, "texmf_casefold_search");
    if (val && *val && *val != '0' && *val != 'f' && *val != 'F'
        && *val != 'n' && *val != 'N')
      kpse->casefold_search = 2;
    else
      kpse->casefold_search = 1;
    if (val)
      free (val);
  }

  return kpse->casefold_search == 2;
}

/* BangTex: in-process per-directory listing cache for both exact-case and
   case-insensitive Kpathsea disk searches.  Avoids thousands of redundant
   opendir/getdents64/access calls on nonexistent probes (such as .fontspec),
   while open_output / runsystem / maketex invalidate affected directories so
   newly written files are always immediately visible.  */

typedef struct kpse_dir_cache_entry {
  string dir_path;
  unsigned path_hash;
  boolean has_stat;
  dev_t dev;
  ino_t ino;
  int state; /* 0 = missing (ENOENT/ENOTDIR), 1 = loaded, 2 = unreadable */
  unsigned count;
  string *names;          /* sorted lexicographically by strcmp */
  unsigned *lower_hashes; /* FNV-1a hash of ASCII-lowercased names[i] */
  unsigned bucket_mask;
  int *bucket_head;
  int *bucket_next;
  struct kpse_dir_cache_entry *next;
} kpse_dir_cache_entry;

#define KPSE_DIR_CACHE_BUCKETS 256

typedef struct kpse_dir_cache {
  kpse_dir_cache_entry *buckets[KPSE_DIR_CACHE_BUCKETS];
} kpse_dir_cache;

static unsigned
fnv1a_exact (const_string s, size_t len)
{
  unsigned h = 2166136261u;
  size_t i;
  for (i = 0; i < len; i++) {
    h ^= (unsigned char) s[i];
    h *= 16777619u;
  }
  return h;
}

static unsigned
fnv1a_lower (const_string s, size_t len)
{
  unsigned h = 2166136261u;
  size_t i;
  for (i = 0; i < len; i++) {
    h ^= ascii_tolower ((unsigned char) s[i]);
    h *= 16777619u;
  }
  return h;
}

static int
cmp_dir_entry_name (const void *a, const void *b)
{
  const_string sa = *(const_string const *) a;
  const_string sb = *(const_string const *) b;
  return strcmp (sa, sb);
}

static void
dir_cache_entry_free (kpse_dir_cache_entry *e)
{
  unsigned i;
  if (!e)
    return;
  if (e->names) {
    for (i = 0; i < e->count; i++)
      free (e->names[i]);
    free (e->names);
  }
  if (e->lower_hashes)
    free (e->lower_hashes);
  if (e->bucket_head)
    free (e->bucket_head);
  if (e->bucket_next)
    free (e->bucket_next);
  if (e->dir_path)
    free (e->dir_path);
  free (e);
}

void
kpathsea_dir_cache_clear (kpathsea kpse)
{
  kpse_dir_cache *cache;
  unsigned b;

  if (!kpse || !kpse->dir_cache)
    return;
  cache = (kpse_dir_cache *) kpse->dir_cache;
  for (b = 0; b < KPSE_DIR_CACHE_BUCKETS; b++) {
    kpse_dir_cache_entry *e = cache->buckets[b];
    while (e) {
      kpse_dir_cache_entry *next = e->next;
      dir_cache_entry_free (e);
      e = next;
    }
    cache->buckets[b] = NULL;
  }
  free (cache);
  kpse->dir_cache = NULL;
}

/* Return normalized directory length (stripping trailing slashes except "/"). */
static size_t
norm_dir_len (const_string s, size_t len)
{
  while (len > 1 && IS_DIR_SEP (s[len - 1]))
    len--;
  return len;
}

void
kpathsea_dir_cache_invalidate_file (kpathsea kpse, const_string filename)
{
  kpse_dir_cache *cache;
  const_string p;
  const_string last_sep = NULL;
  string parent = NULL;
  size_t parent_len;
  struct stat st;
  boolean have_st = false;
  unsigned b;

  if (!kpse || !kpse->dir_cache || !filename || !*filename)
    return;
  cache = (kpse_dir_cache *) kpse->dir_cache;

  for (p = filename; *p; p++) {
    if (IS_DIR_SEP (*p))
      last_sep = p;
  }
  if (!last_sep) {
    parent = xstrdup (".");
    parent_len = 1;
  } else if (last_sep == filename) {
    parent = xstrdup (DIR_SEP_STRING);
    parent_len = 1;
  } else {
    parent_len = norm_dir_len (filename, (size_t) (last_sep - filename));
    parent = XTALLOC (parent_len + 1, char);
    memcpy (parent, filename, parent_len);
    parent[parent_len] = '\0';
  }

  if (stat (parent, &st) == 0)
    have_st = true;

  for (b = 0; b < KPSE_DIR_CACHE_BUCKETS; b++) {
    kpse_dir_cache_entry **pp = &cache->buckets[b];
    while (*pp) {
      kpse_dir_cache_entry *e = *pp;
      boolean match = (STREQ (e->dir_path, parent))
                      || (have_st && e->has_stat
                          && e->dev == st.st_dev && e->ino == st.st_ino);
      if (match) {
        *pp = e->next;
        dir_cache_entry_free (e);
      } else {
        pp = &e->next;
      }
    }
  }
  free (parent);
}

static kpse_dir_cache_entry *
dir_cache_get (kpathsea kpse, const_string raw_dir, size_t raw_len)
{
  kpse_dir_cache *cache;
  const_string dir_ptr;
  size_t dir_len;
  unsigned h;
  unsigned bucket;
  kpse_dir_cache_entry *e;
  DIR *dir;
  struct dirent *de;
  unsigned cap = 0;
  unsigned count = 0;
  string *names = NULL;

  if (raw_len == 0) {
    dir_ptr = ".";
    dir_len = 1;
  } else {
    dir_ptr = raw_dir;
    dir_len = norm_dir_len (raw_dir, raw_len);
  }

  cache = (kpse_dir_cache *) kpse->dir_cache;
  if (!cache) {
    cache = (kpse_dir_cache *) xcalloc (1, sizeof (kpse_dir_cache));
    kpse->dir_cache = cache;
  }

  h = fnv1a_exact (dir_ptr, dir_len);
  bucket = h & (KPSE_DIR_CACHE_BUCKETS - 1);
  for (e = cache->buckets[bucket]; e; e = e->next) {
    if (e->path_hash == h && strlen (e->dir_path) == dir_len
        && memcmp (e->dir_path, dir_ptr, dir_len) == 0)
      return e;
  }

  e = (kpse_dir_cache_entry *) xcalloc (1, sizeof (kpse_dir_cache_entry));
  e->dir_path = XTALLOC (dir_len + 1, char);
  memcpy (e->dir_path, dir_ptr, dir_len);
  e->dir_path[dir_len] = '\0';
  e->path_hash = h;

  dir = opendir (e->dir_path);
  if (!dir) {
    int err = errno;
    e->state = (err == ENOENT || err == ENOTDIR) ? 0 : 2;
  } else {
    struct stat st;
    if (fstat (dirfd (dir), &st) == 0) {
      e->has_stat = true;
      e->dev = st.st_dev;
      e->ino = st.st_ino;
    }
    while ((de = readdir (dir)) != NULL) {
      const_string entry = de->d_name;
      if (entry[0] == '.'
          && (entry[1] == '\0' || (entry[1] == '.' && entry[2] == '\0')))
        continue;
      if (count == cap) {
        cap = cap ? (cap * 2) : 32;
        XRETALLOC (names, cap, string);
      }
      names[count++] = xstrdup (entry);
    }
    closedir (dir);

    e->state = 1;
    e->count = count;
    e->names = names;
    if (count > 0) {
      unsigned nb = 8;
      unsigned i;
      int idx;

      qsort (names, count, sizeof (string), cmp_dir_entry_name);
      while (nb < count * 2)
        nb <<= 1;
      e->bucket_mask = nb - 1;
      e->lower_hashes = XTALLOC (count, unsigned);
      e->bucket_head = XTALLOC (nb, int);
      e->bucket_next = XTALLOC (count, int);
      for (i = 0; i < nb; i++)
        e->bucket_head[i] = -1;
      for (i = 0; i < count; i++)
        e->lower_hashes[i] = fnv1a_lower (names[i], strlen (names[i]));
      /* Insert in reverse so every hash chain stays in ascending sorted order. */
      for (idx = (int) count - 1; idx >= 0; idx--) {
        unsigned slot = e->lower_hashes[idx] & e->bucket_mask;
        e->bucket_next[idx] = e->bucket_head[slot];
        e->bucket_head[slot] = idx;
      }
    }
  }

  e->next = cache->buckets[bucket];
  cache->buckets[bucket] = e;
  return e;
}

/* Look up NAME via the in-process directory cache.  When CASEFOLD is false,
   behaves like kpathsea_readable_file (returns NAME on hit, NULL on miss).
   When CASEFOLD is true, returns a newly allocated path for the
   lexicographically smallest readable ASCII case-insensitive match, or NULL. */
static string
cached_readable_file (kpathsea kpse, string name, boolean casefold)
{
  const_string p;
  const_string last_sep = NULL;
  const_string base;
  const_string dir_ptr;
  size_t dir_len;
  size_t prefix_len;
  kpse_dir_cache_entry *e;
  unsigned lh;
  int idx;

  if (!name || !*name)
    return NULL;

  for (p = name; *p; p++) {
    if (IS_DIR_SEP (*p))
      last_sep = p;
  }

  if (last_sep) {
    base = last_sep + 1;
    if (!*base)
      return casefold ? NULL : kpathsea_readable_file (kpse, name);
    prefix_len = (size_t) (last_sep - name) + 1;
    if (last_sep == name) {
      dir_ptr = DIR_SEP_STRING;
      dir_len = 1;
    } else {
      dir_ptr = name;
      dir_len = (size_t) (last_sep - name);
    }
  } else {
    base = name;
    prefix_len = 0;
    dir_ptr = ".";
    dir_len = 1;
  }

  if (STREQ (base, ".") || STREQ (base, ".."))
    return casefold ? NULL : kpathsea_readable_file (kpse, name);

  e = dir_cache_get (kpse, dir_ptr, dir_len);
  if (e->state == 0)
    return NULL;
  if (e->state == 2)
    return casefold ? NULL : kpathsea_readable_file (kpse, name);
  if (e->count == 0)
    return NULL;

  lh = fnv1a_lower (base, strlen (base));
  for (idx = e->bucket_head[lh & e->bucket_mask];
       idx >= 0;
       idx = e->bucket_next[idx]) {
    if (e->lower_hashes[idx] != lh)
      continue;
    if (!casefold) {
      if (STREQ (e->names[idx], base))
        return kpathsea_readable_file (kpse, name);
    } else {
      if (ascii_strcaseeq (e->names[idx], base)) {
        size_t entry_len = strlen (e->names[idx]);
        string candidate = XTALLOC (prefix_len + entry_len + 1, char);
        if (prefix_len > 0)
          memcpy (candidate, name, prefix_len);
        memcpy (candidate + prefix_len, e->names[idx], entry_len + 1);
        if (kpathsea_readable_file (kpse, candidate)) {
#ifdef KPSE_DEBUG
          if (KPATHSEA_DEBUG_P (KPSE_DEBUG_SEARCH))
            DEBUGF3 ("  casefold_readable_file(%s) in %s => %s\n",
                     base, e->dir_path, candidate);
#endif /* KPSE_DEBUG */
          return candidate;
        }
        free (candidate);
      }
    }
  }

  return NULL;
}

static string
casefold_readable_file (kpathsea kpse, const_string name)
{
  return cached_readable_file (kpse, (string) name, true);
}
#else /* WIN32 || MONOCASE_FILENAMES */
void
kpathsea_dir_cache_clear (kpathsea kpse)
{
  (void) kpse;
}

void
kpathsea_dir_cache_invalidate_file (kpathsea kpse, const_string filename)
{
  (void) kpse;
  (void) filename;
}

static boolean
casefold_search_p (kpathsea kpse)
{
  (void) kpse;
  return false;
}

static string
cached_readable_file (kpathsea kpse, string name, boolean casefold)
{
  if (casefold)
    return NULL;
  return kpathsea_readable_file (kpse, name);
}

static string
casefold_readable_file (kpathsea kpse, const_string name)
{
  (void) kpse;
  (void) name;
  return NULL;
}
#endif /* WIN32 || MONOCASE_FILENAMES */

/* Concatenate each element in DIRS with NAME (assume each ends with a
   /, to save time).  If SEARCH_ALL is false, return the first readable
   regular file.  Else continue to search for more.  In any case, if
   none, return a list containing just NULL.

   We keep a single buffer for the potential filenames and reallocate
   only when necessary.  I'm not sure it's noticeably faster, but it
   does seem cleaner.  (We do waste a bit of space in the return
   value, though, since we don't shrink it to the final size returned.)  */

#define INIT_ALLOC 75  /* Doesn't much matter what this number is.  */

static str_list_type
dir_list_search (kpathsea kpse, str_llist_type *dirs, const_string name,
                 boolean search_all, boolean casefold)
{
  str_llist_elt_type *elt;
  str_list_type ret;
  unsigned name_len = strlen (name);
  unsigned allocated = INIT_ALLOC;
  string potential = (string)xmalloc (allocated);

  ret = str_list_init ();

  for (elt = *dirs; elt; elt = STR_LLIST_NEXT (*elt))
    {
      const_string dir = STR_LLIST (*elt);
      unsigned dir_len = strlen (dir);
      string found;

      while (dir_len + name_len + 1 > allocated)
        {
          allocated += allocated;
          XRETALLOC (potential, allocated, char);
        }

      strcpy (potential, dir);
      strcat (potential, name);

      found = cached_readable_file (kpse, potential, casefold);

      if (found)
        {
          str_list_add (&ret, found);

          /* Move this element towards the top of the list.  */
          str_llist_float (dirs, elt);

          /* If caller only wanted one file returned, no need to
             terminate the list with NULL; the caller knows to only look
             at the first element.  */
          if (!search_all) {
            if (found != potential)
              free (potential);
            return ret;
          }

          /* Start new filename if potential was stored in ret.  */
          if (found == potential) {
            allocated = INIT_ALLOC;
            potential = (string)xmalloc (allocated);
          }
        }
    }

  /* If we get here, either we didn't find any files, or we were finding
     all the files.  But we're done with the last filename, anyway.  */
  free (potential);

  return ret;
}

/* Note: NAMES[i] is not modified.  */
static str_list_type
dir_list_search_list (kpathsea kpse, str_llist_type *dirs, string* names,
                      boolean search_all, boolean casefold)
{
  str_llist_elt_type *elt;
  str_list_type ret;
  unsigned allocated = INIT_ALLOC;
  string potential = XTALLOC(allocated, char);

  ret = str_list_init ();

  for (elt = *dirs; elt; elt = STR_LLIST_NEXT(*elt)) {
      const_string dir = STR_LLIST (*elt);
      unsigned dir_len = strlen (dir);
      int i;

      for (i = 0; names[i]; i++) {
          const_string name = names[i];
          unsigned name_len;
          string found;

          /* Don't bother with absolute & explicit relative. */
          if (kpathsea_absolute_p(kpse, name, true))
              continue;

          name_len = strlen(name);

          while (dir_len + name_len + 1 > allocated) {
              allocated += allocated;
              XRETALLOC (potential, allocated, char);
          }

          strcpy (potential, dir);
          strcat (potential+dir_len, name);

          found = cached_readable_file (kpse, potential, casefold);

          if (found) {
              str_list_add (&ret, found);

              /* Move this element towards the top of the list.  */
              str_llist_float (dirs, elt);

              /* If caller only wanted one file returned, no need to
                 terminate the list with NULL; the caller knows to only look
                 at the first element.  */
              if (!search_all) {
                  if (found != potential)
                      free (potential);
                  return ret;
              }

              /* Start new filename if potential was stored in ret. */
              if (found == potential) {
                  allocated = INIT_ALLOC;
                  potential = XTALLOC(allocated, char);
              }
          }
      }
  }

  /* If we get here, either we didn't find any files, or we were finding
     all the files.  But we're done with the last filename, anyway.  */
  free (potential);

  return ret;
}

/* This is called when NAME is absolute or explicitly relative; if it's
   readable, return (a list containing) it; otherwise, return NULL.  */

static str_list_type
absolute_search (kpathsea kpse, string name)
{
  str_list_type ret_list;
  string found = kpathsea_readable_file (kpse, name);

  if (!found && casefold_search_p (kpse))
    found = casefold_readable_file (kpse, name);

  /* Some old compilers can't initialize structs.  */
  ret_list = str_list_init ();

  /* If NAME wasn't found (or a new casefolded copy was returned),
     free the expansion.  */
  if (name != found)
    free (name);

  /* Add `found' to the return list even if it's null; that tells
     the caller we didn't find anything.  */
  str_list_add (&ret_list, found);

  return ret_list;
}

/* This is the hard case -- look for NAME in PATH.  If ALL is false,
   return the first file found.  Otherwise, search all elements of PATH.  */

static str_list_type
path_search (kpathsea kpse, const_string path,  string name,
             boolean must_exist,  boolean all)
{
  string elt;
  str_list_type ret_list;
  boolean done = false;
  boolean allow_casefold = casefold_search_p (kpse);
  ret_list = str_list_init (); /* some compilers lack struct initialization */

  for (elt = kpathsea_path_element (kpse, path); !done && elt;
       elt = kpathsea_path_element (kpse, NULL)) {
    str_list_type *found;
    boolean allow_disk_search = true;

    if (*elt == '!' && *(elt + 1) == '!') {
      /* Those magic leading chars in a path element means don't search the
         disk for this elt.  And move past the magic to get to the name.  */
      allow_disk_search = false;
      elt += 2;
    }

    /* See elt-dirs.c for side effects of this function */
    kpathsea_normalize_path(kpse, elt);

    /* Try ls-R, unless we're searching for texmf.cnf.  Our caller
       (search), also tests first_search, and does the resetting.  */
    found = kpse->followup_search ? kpathsea_db_search (kpse, name, elt, all)
                                  : NULL;

    /* Search the filesystem if (1) the path spec allows it, and either
         (2a) we are searching for texmf.cnf ; or
         (2b) no db exists; or
         (2c) no db's are relevant to this elt; or
         (3) MUST_EXIST && NAME was not in the db.
       In (2*), `found' will be NULL.
       In (3),  `found' will be an empty list. */
    if (allow_disk_search && (!found || (must_exist && !STR_LIST (*found)))) {
        str_llist_type *dirs = kpathsea_element_dirs (kpse, elt);
      if (dirs && *dirs) {
        if (!found)
          found = XTALLOC1 (str_list_type);
        *found = dir_list_search (kpse, dirs, name, all, false);
        if (allow_casefold && !STR_LIST (*found))
          *found = dir_list_search (kpse, dirs, name, all, true);
      }
    }

    /* Did we find anything anywhere?  */
    if (found && STR_LIST (*found)) {
      if (all)
        str_list_concat (&ret_list, *found);
      else {
        str_list_add (&ret_list, STR_LIST_ELT (*found, 0));
        done = true;
      }
    }

    /* Free the list space, if any (but not the elements).  */
    if (found) {
      str_list_free (found);
      free (found);
    }
  }

  /* Free the expanded name we were passed.  It can't be in the return
     list, since the path directories got unconditionally prepended.  */
  free (name);

  return ret_list;
}

/* Search PATH for ORIGINAL_NAME.  If ALL is false, or ORIGINAL_NAME is
   absolute_p, check ORIGINAL_NAME itself.  Otherwise, look at each
   element of PATH for the first readable ORIGINAL_NAME.

   Always return a list; if no files are found, the list will
   contain just NULL.  If ALL is true, the list will be
   terminated with NULL.  */

static string *
search (kpathsea kpse, const_string path,  const_string original_name,
        boolean must_exist,  boolean all)
{
  str_list_type ret_list;
  string name;
  boolean absolute_p;

#ifdef __DJGPP__
  /* We will use `stat' heavily, so let's request for
     the fastest possible version of `stat', by telling
     it what members of struct stat do we really need.

     We need to set this on each call because this is a
     library function; the caller might need other options
     from `stat'.  Thus save the flags and restore them
     before exit.

     This call tells `stat' that we do NOT need to recognize
     executable files (neither by an extension nor by a magic
     signature); that we do NOT need time stamp of root directories;
     and that we do NOT need the write access bit in st_mode.

     Note that `kpse_set_program_name' needs the EXEC bits,
     but it was already called by the time we get here.  */
  unsigned short save_djgpp_flags  = _djstat_flags;

  _djstat_flags = _STAT_EXEC_MAGIC | _STAT_EXEC_EXT
                  | _STAT_ROOT_TIME | _STAT_WRITEBIT;
#endif

  /* Make a leading ~ count as an absolute filename, and expand $FOO's.  */
  name = kpathsea_expand (kpse, original_name);

  /* If the first name is absolute or explicitly relative, no need to
     consider PATH at all.  */
  absolute_p = kpathsea_absolute_p (kpse, name, true);

#ifdef KPSE_DEBUG
  if (KPATHSEA_DEBUG_P (KPSE_DEBUG_SEARCH))
    DEBUGF4 ("start search(file=%s, must_exist=%d, find_all=%d, path=%s).\n",
             name, must_exist, all, path);
#endif /* KPSE_DEBUG */

  /* Find the file(s). */
  ret_list = absolute_p ? absolute_search (kpse, name)
                        : path_search (kpse, path, name, must_exist, all);

  /* Append NULL terminator if we didn't find anything at all, or we're
     supposed to find ALL and the list doesn't end in NULL now.  */
  if (STR_LIST_LENGTH (ret_list) == 0
      || (all && STR_LIST_LAST_ELT (ret_list) != NULL))
    str_list_add (&ret_list, NULL);

  /* The very first search is for texmf.cnf.  We can't log that, since
     we want to allow setting TEXMFLOG in texmf.cnf.  */
  if (kpse->followup_search == false) {
    kpse->followup_search = true;
  } else {
    /* Record the filenames we found, if desired.  And wrap them in a
       debugging line if we're doing that.  */
#ifdef KPSE_DEBUG
    if (KPATHSEA_DEBUG_P (KPSE_DEBUG_SEARCH))
      DEBUGF1 ("search(%s) =>", original_name);
#endif /* KPSE_DEBUG */
    log_search (kpse, ret_list);
#ifdef KPSE_DEBUG
    if (KPATHSEA_DEBUG_P (KPSE_DEBUG_SEARCH))
      putc ('\n', stderr);
#endif /* KPSE_DEBUG */
  }

#ifdef __DJGPP__
  /* Undo any side effects.  */
  _djstat_flags = save_djgpp_flags;
#endif

  return STR_LIST (ret_list);
}

/* Search PATH for NAMES.

   Always return a list; if no files are found, the list will
   contain just NULL.  If ALL is true, the list will be
   terminated with NULL.  */

string *
kpathsea_path_search_list_generic (kpathsea kpse,
                                   const_string path, string* names,
                                   boolean must_exist, boolean all)
{
  str_list_type ret_list;
  string* namep;
  string elt;
  boolean done = false;
  boolean all_absolute = true;
  boolean any_absolute = false;
  boolean allow_casefold = casefold_search_p (kpse);

#ifdef __DJGPP__
  /* We will use `stat' heavily, so let's request for
     the fastest possible version of `stat', by telling
     it what members of struct stat do we really need.

     We need to set this on each call because this is a
     library function; the caller might need other options
     from `stat'.  Thus save the flags and restore them
     before exit.

     This call tells `stat' that we do NOT need to recognize
     executable files (neither by an extension nor by a magic
     signature); that we do NOT need time stamp of root directories;
     and that we do NOT need the write access bit in st_mode.

     Note that `kpse_set_program_name' needs the EXEC bits,
     but it was already called by the time we get here.  */
  unsigned short save_djgpp_flags  = _djstat_flags;

  _djstat_flags = _STAT_EXEC_MAGIC | _STAT_EXEC_EXT
                  | _STAT_ROOT_TIME | _STAT_WRITEBIT;
#endif

  ret_list = str_list_init();

#ifdef KPSE_DEBUG
  if (KPATHSEA_DEBUG_P (KPSE_DEBUG_SEARCH)) {
    DEBUGF1  ("start search(files=[%s", *names);
    for (namep = names+1; *namep != NULL; namep++) {
      fputc(' ', stderr);
      fputs(*namep, stderr);
    }
    fprintf (stderr, "], must_exist=%d, find_all=%d, path=%s).\n",
             must_exist, all, path);
  }
#endif /* KPSE_DEBUG */

  /* FIXME: is this really true?  No need to do any expansion on names.  */

  /* First catch any absolute or explicit relative names (exact match). */
  for (namep = names; *namep; namep++) {
    if (kpathsea_absolute_p (kpse, *namep, true)) {
      any_absolute = true;
      if (kpathsea_readable_file (kpse, *namep)) {
        str_list_add (&ret_list, xstrdup(*namep));
        if (!all)
          goto out;
      }
    } else {
      all_absolute = false;
    }
  }
  /* Fall back to case-insensitive basename search for absolute or
     explicitly relative names when no exact match was found. */
  if (allow_casefold && any_absolute && STR_LIST_LENGTH (ret_list) == 0) {
    for (namep = names; *namep; namep++) {
      if (kpathsea_absolute_p (kpse, *namep, true)) {
        string found = casefold_readable_file (kpse, *namep);
        if (found) {
          str_list_add (&ret_list, found);
          if (!all)
            goto out;
        }
      }
    }
  }
  /* Shortcut: if we were only given absolute/explicit relative names,
     we can skip the rest.  Typically, if one name is absolute, they
     all are, because our caller derived them from each other. */
  if (all_absolute)
      goto out;

  /* Look at each path element in turn. */
  for (elt = kpathsea_path_element (kpse, path); !done && elt;
       elt = kpathsea_path_element (kpse, NULL))
  {
    str_list_type *found;
    boolean allow_disk_search = true;
    if (elt[0] == '!' && elt[1] == '!') {
      /* !! magic -> disallow disk searches. */
      allow_disk_search = false;
      elt += 2;
    }

    /* See elt-dirs.c for side effects of this function. */
    kpathsea_normalize_path (kpse, elt);

    /* Try ls-R, unless we're searching for texmf.cnf. */
    found = kpse->followup_search
            ? kpathsea_db_search_list (kpse, names, elt, all) : NULL;

    /* Search the filesystem if (1) the path spec allows it, and either
         (2a) we are searching for texmf.cnf ; or
         (2b) no db exists; or
         (2c) no db's are relevant to this elt; or
         (3) MUST_EXIST && NAME was not in the db.
       In (2*), `found' will be NULL.
       In (3),  `found' will be an empty list. */
    if (allow_disk_search && (!found || (must_exist && !STR_LIST(*found)))) {
        str_llist_type *dirs = kpathsea_element_dirs (kpse, elt);
      if (dirs && *dirs) {
        if (!found)
          found = XTALLOC1 (str_list_type);
        *found = dir_list_search_list (kpse, dirs, names, all, false);
        if (allow_casefold && !STR_LIST (*found))
          *found = dir_list_search_list (kpse, dirs, names, all, true);
      }
    }

    /* Did we find anything? */
    if (found && STR_LIST (*found)) {
      if (all) {
        str_list_concat (&ret_list, *found);
      } else {
        str_list_add (&ret_list, STR_LIST_ELT (*found, 0));
        done = true;
      }
    }
  }

 out:
  /* Uniqify, since our paths can often end up finding the same file
     more than once.  */
  str_list_uniqify (&ret_list);

  /* Add NULL if we will be returning multiple elements.  */
  if (STR_LIST_LENGTH (ret_list) == 0
      || (all && STR_LIST_LAST_ELT (ret_list) != NULL))
    str_list_add (&ret_list, NULL);

  if (kpse->followup_search == false) {
    kpse->followup_search = true;
  } else {
    /* Record the filenames we found, if desired.  And wrap them in a
       debugging line if we're doing that.  */
#ifdef KPSE_DEBUG
    if (KPATHSEA_DEBUG_P (KPSE_DEBUG_SEARCH)) {
      DEBUGF1 ("search([%s", *names);
      for (namep = names+1; *namep != NULL; namep++) {
        fputc (' ', stderr);
        fputs (*namep, stderr);
      }
      fputs ("]) =>", stderr);
    }
#endif /* KPSE_DEBUG */
    log_search (kpse, ret_list);
#ifdef KPSE_DEBUG
    if (KPATHSEA_DEBUG_P (KPSE_DEBUG_SEARCH))
      putc ('\n', stderr);
#endif /* KPSE_DEBUG */
  }

#ifdef __DJGPP__
  /* Undo any side effects.  */
  _djstat_flags = save_djgpp_flags;
#endif

  return STR_LIST (ret_list);
}

/* Search PATH for the first NAME according to MUST_EXIST.  */

string
kpathsea_path_search (kpathsea kpse, const_string path, const_string name,
                      boolean must_exist)
{
  string *ret_list = search (kpse, path, name, must_exist, false);
  string ret = *ret_list;
  free (ret_list);
  return ret;
}

/* Search PATH for all files named NAME.  Might have been better not
   to assert `must_exist' here, but it's too late to change.  */

string *
kpathsea_all_path_search (kpathsea kpse, const_string path, const_string name)
{
    string *ret = search (kpse, path, name, true, true);
  return ret;
}

#if defined (KPSE_COMPAT_API)

string
kpse_path_search (const_string path,  const_string name, boolean must_exist)
{
    return kpathsea_path_search (kpse_def, path,  name, must_exist);
}

string *
kpse_all_path_search (const_string path,  const_string name)
{
    return kpathsea_all_path_search (kpse_def,  path, name);
}
#endif


#ifdef TEST

void
test_path_search (const_string path, const_string file)
{
  string answer;
  string *answer_list;

  printf ("\nSearch %s for %s:\t", path, file);
  answer = kpse_path_search (path, file, 0);
  puts (answer ? answer : "(nil)");

  printf ("Search %s for all %s:\t", path, file);
  answer_list = kpse_all_path_search (path, file);
  putchar ('\n');
  while (*answer_list)
    {
      putchar ('\t');
      puts (*answer_list);
      answer_list++;
    }
}

#define TEXFONTS "/usr/local/lib/tex/fonts"

int
main (int argc, char **argv)
{
  kpse_set_program_name(argv[0], NULL);
  /* All lists end with NULL.  */
  test_path_search (".", "nonexistent");
  test_path_search (".", "/nonexistent");
  test_path_search ("/k" ENV_SEP_STRING ".", "kpathsea.texi");
  test_path_search ("/k" ENV_SEP_STRING ".", "/etc/fstab");
  test_path_search ("." ENV_SEP_STRING TEXFONTS "//", "cmr10.tfm");
  test_path_search ("." ENV_SEP_STRING TEXFONTS "//", "logo10.tfm");
  test_path_search (TEXFONTS "//times" ENV_SEP_STRING "."
                    ENV_SEP_STRING ENV_SEP_STRING, "ptmr.vf");
  test_path_search (TEXFONTS "/adobe//" ENV_SEP_STRING
                    "/usr/local/src/TeX+MF/typefaces//", "plcr.pfa");

  test_path_search ("~karl", ".bashrc");
  test_path_search ("/k", "~karl/.bashrc");

  xputenv ("NONEXIST", "nonexistent");
  test_path_search (".", "$NONEXISTENT");
  xputenv ("KPATHSEA", "kpathsea");
  test_path_search ("/k" ENV_SEP_STRING ".", "$KPATHSEA.texi");
  test_path_search ("/k" ENV_SEP_STRING ".", "${KPATHSEA}.texi");
  test_path_search ("$KPATHSEA" ENV_SEP_STRING ".", "README");
  test_path_search ("." ENV_SEP_STRING "$KPATHSEA", "README");

  return 0;
}

#endif /* TEST */


/*
Local variables:
standalone-compile-command: "gcc -posix -g -I. -I.. -DTEST pathsearch.c kpathsea.a"
End:
*/

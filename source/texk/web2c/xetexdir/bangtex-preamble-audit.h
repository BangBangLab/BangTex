/* Opt-in runtime side-effect auditor for BangTex static preamble dumping.
   Inactive (single zero-int check) unless BANGTEX_PREAMBLE_AUDIT=PATH is set. */
#ifndef BANGTEX_PREAMBLE_AUDIT_H
#define BANGTEX_PREAMBLE_AUDIT_H

#ifdef __cplusplus
extern "C" {
#endif

extern int bangtex_preamble_audit_active;

extern void bangtex_preamble_audit_init (void);
extern void bangtex_preamble_audit_event (int kind, int a, int b);
extern void bangtex_preamble_audit_special (int pool_start, int pool_end);

#define BANGTEX_AUDIT_CLOCK         1   /* a: 0=time,1=day,2=month,3=year */
#define BANGTEX_AUDIT_ELAPSED       2
#define BANGTEX_AUDIT_RANDOM        3   /* a: 0=seed,1=uniform,2=normal,3=setseed */
#define BANGTEX_AUDIT_CREATIONDATE  4
#define BANGTEX_AUDIT_FILEMODDATE   5
#define BANGTEX_AUDIT_OPENIN        6   /* a: stream, b: opened(0/1) */
#define BANGTEX_AUDIT_OPENOUT       7   /* a: stream */
#define BANGTEX_AUDIT_WRITE         8   /* a: stream, b: immediate(0/1) */
#define BANGTEX_AUDIT_UNSAFE_MODE   10  /* a: nest_ptr, b: mode */
#define BANGTEX_AUDIT_PAGE_NONEMPTY 11  /* a: page_contents */
#define BANGTEX_AUDIT_OPEN_WRITE    12  /* a: stream still open at dump */
#define BANGTEX_AUDIT_PAGE_NODE     13  /* a: type, b: subtype */
#define BANGTEX_AUDIT_CONTRIB_NODE  14  /* a: type, b: subtype */
#define BANGTEX_AUDIT_OPEN_READ     15  /* a: stream still open at dump */
#define BANGTEX_AUDIT_DEFERRED_WR   16  /* a: deferred write stream (<=17) */

#ifdef __cplusplus
}
#endif

#endif /* BANGTEX_PREAMBLE_AUDIT_H */

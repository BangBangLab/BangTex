/* Only included by the isolated diagnostic interpreter. */
typedef unsigned long long btstamp;
extern btstamp btbegin(void);
extern void btfinish(btstamp, int);
extern void btcount(int);

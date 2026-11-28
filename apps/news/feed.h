/* feed.h: the news app's streaming RSS 2.0 / Atom scanner (docs/news-app.md §3).
 *
 * The orb lands a feed's body in an OS buffer (up to 256 KB, PSRAM) and the app reads it in
 * pieces; nf_feed takes each piece as it comes and keeps only what a story needs: its title,
 * its summary and its date. Memory is fixed (one nf_scan_t), there is no recursion and no
 * tree, so a hostile feed (nesting a million deep, one item of 200 KB, a tag that never
 * closes) costs time bounded by its length and never more memory.
 *
 * What it understands, and nothing more:
 *   - elements, start and end tags with attributes (quoted values may hold '>'), empty tags;
 *   - comments, processing instructions, a DOCTYPE (with an internal subset), CDATA;
 *   - entities in text: the five XML ones, decimal and hex character references;
 *   - RSS 2.0 (<rss><channel><item>), RSS 1.0 (<rdf:RDF><item>) and Atom (<feed><entry>);
 *     in an item: title, description / summary / content (Atom's, when it has no summary),
 *     pubDate / dc:date / published / updated.
 * A summary's own HTML (escaped, or inside CDATA) is stripped to its words afterwards, with a
 * second pass of entities including the common HTML names (&nbsp; &rsquo; ...).
 *
 * Pure C over <stdint.h> and <string.h>: the host suite (tools/host_news_test.py) compiles
 * it as it stands. */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define NF_TITLE_MAX   160     /* a story's title kept, folded to ASCII, NUL included */
#define NF_SUM_MAX     420     /* its summary kept */
#define NF_RAW_TITLE   480     /* the raw bytes collected for a title (entities decoded) */
#define NF_RAW_SUM    2400     /* ... for a summary: room for a paragraph of HTML around it */
#define NF_RAW_DATE     48
#define NF_NAME_MAX     24     /* an element name kept for matching; longer never matches */

typedef struct {
    char    title[NF_TITLE_MAX];
    char    sum[NF_SUM_MAX];
    int64_t when;              /* unix seconds, 0 = the item named no date we can read */
} nf_item_t;

/* Called for every item with a title; answer false to stop the scan (enough stories). */
typedef bool (*nf_emit_fn)(void *ctx, const nf_item_t *it);

enum { NF_OK = 0, NF_NOT_FEED = -1, NF_EMPTY = -2 };           /* nf_end */

typedef struct {
    nf_emit_fn emit;
    void      *ctx;
    uint8_t    mode, qchar;    /* the lexer's state and an attribute's open quote */
    uint8_t    root;           /* 0 not seen, 1 a feed, 2 something else */
    uint8_t    stopped;
    uint8_t    field;          /* the item field being collected, NFF_* */
    uint8_t    self_close;     /* the tag being read ended in '/' */
    uint8_t    is_end;         /* the tag being read is an end tag */
    uint8_t    have_sum;       /* the item's summary came from a summary/description */
    int32_t    depth;          /* element depth (counted, never recursed) */
    int32_t    item_depth;     /* the open item's depth, 0 = none open */
    int32_t    field_depth;
    uint32_t   items;          /* items emitted */
    uint16_t   nlen, klen;     /* the name and the bang/entity scratch used */
    char       name[NF_NAME_MAX + 1];
    char       scratch[12];    /* "<!" lookahead, or an entity's name */
    uint16_t   tlen, slen, dlen;
    char       rt[NF_RAW_TITLE];
    char       rs[NF_RAW_SUM];
    char       rd[NF_RAW_DATE];
    nf_item_t  it;
} nf_scan_t;

void nf_begin(nf_scan_t *s, nf_emit_fn emit, void *ctx);
/* One piece of the body; answers the bytes taken. It stops just after a story is finished
 * (its cleaning and folding are the costly part), so the caller can end its step there and
 * hand the rest of the piece back next time; `stopped` is set once the emitter asked to stop. */
size_t nf_feed(nf_scan_t *s, const char *buf, size_t n);
/* The verdict: NF_OK when a feed root was seen and at least one item came out, NF_EMPTY for
 * a feed with no items, NF_NOT_FEED for anything else (an HTML page, junk, nothing). */
int  nf_end(nf_scan_t *s);

/* RFC 822 ("Sat, 28 Nov 2026 02:40:17 GMT", "+0100", "EST") or ISO 8601
 * ("2026-11-28T02:40:17Z", "+01:00", fractions) to unix seconds; 0 when unreadable. */
int64_t nf_date(const char *s);

/* Decode entities in place (the XML five, numeric, and the common HTML names) into UTF-8,
 * strip tags, and collapse white space: a summary's HTML to its words. Exposed for tests. */
void nf_clean_html(char *s);

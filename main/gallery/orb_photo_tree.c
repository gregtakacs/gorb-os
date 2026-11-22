/* orb_photo_tree.c — the per-app photo tree's addresses; see the header for what they are for.
 *
 * Pure C on purpose, the pattern of orb_photo_fmt.c and main/page/orb_page_rules.c: no IDF
 * include, no allocator, no I/O, so tools/host_photo_tree_test.py compiles this file verbatim and
 * judges every answer against a model of §71's words. The builder is the firmware's one slug-to-
 * folder step (§71 ruling 3), so it is written to be refused-open-proof: it validates its
 * argument with the page rules' own orb_page_slug_ok — the app manifest's rule, never a second
 * copy of it — and it never writes a byte it has not measured, so no argument can put a photo
 * app's originals outside /sd/images/<slug>. The engine's two own folders are named by the
 * header's macros alone, which is what lets one answer drive both the builder and the walk.
 */
#include "orb_photo_tree.h"

#include "orb_page_rules.h"               /* orb_page_slug_ok: THE slug rule, pure as this file */

#include <stdio.h>
#include <string.h>

bool orb_photo_tree_dir(char *out, size_t cap, const char *slug, orb_photo_tree_part_t part)
{
    if (out != NULL && cap > 0) out[0] = '\0';        /* a refusal always leaves out empty */
    if (out == NULL || cap == 0 || slug == NULL || !orb_page_slug_ok(slug))
        return false;
    if ((unsigned int) part > (unsigned int) ORB_PHOTO_TREE_STAGING)
        return false;                                 /* not one of the tree's three parts */
    const char *tail = "";                            /* the originals, and no trailing slash */
    if (part == ORB_PHOTO_TREE_CACHED) tail = "/" ORB_PHOTO_TREE_CACHE;
    else if (part == ORB_PHOTO_TREE_STAGING) tail = "/" ORB_PHOTO_TREE_UP;
    const int n = snprintf(out, cap, ORB_PHOTO_TREE_BASE "/%s%s", slug, tail);
    if (n < 0 || (size_t) n >= cap) {
        out[0] = '\0';                                /* refused whole, not truncated into out */
        return false;
    }
    return true;
}

bool orb_photo_tree_engine_dir(const char *name)
{
    if (name == NULL) return false;
    return strcmp(name, ORB_PHOTO_TREE_CACHE) == 0 || strcmp(name, ORB_PHOTO_TREE_UP) == 0;
}

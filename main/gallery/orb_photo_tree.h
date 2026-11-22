/* orb_photo_tree.h — one app's photo tree on the card, built from its slug (§71 rulings 2, 3).
 *
 * The pure half of the gallery's addressing, the pattern of main/gallery/orb_photo_fmt.c: no
 * IDF include, so tools/host_photo_tree_test.py compiles the .c as it stands. A photo app is
 * named by its slug alone — the folder a photo app's images live in is the slug the OS
 * registered for it, and this is the one place in the firmware that turns that slug into bytes
 * on a card. That is why it is a security boundary: the answer must never leave
 * /sd/images/<slug> whatever the slug argument holds, so the builder judges its argument with
 * orb_page_slug_ok (the app manifest's own rule, §3.2) and refuses before it writes.
 *
 * The engine, the routes and the binds build every photo path through it, and the owner's
 * delete of an uninstalled app's photos walks the same folder (orb_photo_tree_delete). The
 * gallery is today's one holder of the `photos` permission (§71 ruling 1), and its tree is
 * /sd/images/gallery/. */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* §71 ruling 2: every photo app's tree on the card. */
#define ORB_PHOTO_TREE_BASE   "/sd/images"   /* must equal ORB_SD_BASE "/images"; the suite pins it */
#define ORB_PHOTO_TREE_CACHE  ".cache"       /* what the engine derives: disc, thumbnail, preview jpg, peek */
#define ORB_PHOTO_TREE_UP     ".up"          /* upload staging */
#define ORB_PHOTO_SLUG_MAX    24u            /* == ORB_PAGE_SLUG_MAX, NUL included; the suite pins it */
#define ORB_PHOTO_TREE_DIR_MAX 64u           /* == ORB_FILES_DIR_MAX; every answer fits, NUL included */

typedef enum {
    ORB_PHOTO_TREE_ORIGINALS = 0,   /* /sd/images/<slug>         the originals, subfolders = albums */
    ORB_PHOTO_TREE_CACHED    = 1,   /* /sd/images/<slug>/.cache  */
    ORB_PHOTO_TREE_STAGING   = 2,   /* /sd/images/<slug>/.up     */
} orb_photo_tree_part_t;

/* The one builder (§71 ruling 3: the folder is built from the slug the OS registered, never from
 * request input — callers pass orb_app_t.slug, and this still refuses anything that is not a slug).
 * true: `out` holds the NUL-terminated absolute dir, no trailing slash.
 * false (out[0] = '\0' whenever out != NULL && cap > 0): out NULL, cap 0, slug NULL, slug failing
 * orb_page_slug_ok(), part outside 0..2, or the answer not fitting cap. */
bool orb_photo_tree_dir(char *out, size_t cap, const char *slug, orb_photo_tree_part_t part);

/* §71 ruling 2: the album walk's question — is this directory entry one of the engine's own two
 * folders? true for exactly ".cache" and ".up" (byte-exact, case-sensitive); false for everything
 * else, NULL included (".Cache", ".cache ", ".up/", "cache", ".", ".." are all false). */
bool orb_photo_tree_engine_dir(const char *name);

/* §71 ruling 6: uninstall keeps an app's photos, and the owner may delete them afterwards. The
 * card calls are bracketed by the caller's lock (orb_sd_lock on the device, a counting fake in
 * the suite): at most ORB_PHOTO_TREE_DEL_BATCH entries per hold, never held across a recursion. */
typedef struct { void (*lock)(void); void (*unlock)(void); } orb_photo_tree_lock_t;
#define ORB_PHOTO_TREE_DEL_DEPTH 4u    /* levels below images/<slug>/ the delete descends */
#define ORB_PHOTO_TREE_DEL_BATCH 16u   /* entries per lock hold */
#define ORB_PHOTO_TREE_PATH_MAX  192u  /* the one path buffer */

/* §71.6: delete app `slug`'s whole photo tree: prefix + orb_photo_tree_dir(slug, ORIGINALS)
 * (prefix "" on the device; a temp dir in the suite), everything in it, then the folder.
 *  0 = gone; 1 = partial (*kept > 0: entries deeper than DEL_DEPTH, names that do not fit the
 *  path buffer, or ones the card refused — they stay, and so does every folder above them);
 * -1 = bad slug / NULL argument; -2 = no such folder; -3 = the folder could not be opened.
 * *removed counts files and folders deleted. lk->lock/unlock bracket every card call, at most
 * DEL_BATCH entries per hold, never held across a batch boundary. lstat, never stat: a symlink
 * (the host suite makes one; FAT has none) is unlinked itself, never followed. One shared path
 * buffer is extended and cut back as the walk descends — no per-level path array on the stack. */
int orb_photo_tree_delete(const char *prefix, const char *slug, const orb_photo_tree_lock_t *lk,
                          uint32_t *removed, uint32_t *kept);

#ifdef __cplusplus
}
#endif

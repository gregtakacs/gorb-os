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

#include <dirent.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/* lstat on the host, where the suite plants a symlink; FAT has no links, and the IDF VFS
 * implements no lstat (newlib only declares it), so the device asks stat — the same answer. */
#ifdef ESP_PLATFORM
#define TREE_LSTAT stat
#else
#define TREE_LSTAT lstat
#endif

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

/* ---- §71.6: the delete of one uninstalled app's photos -----------------------------------
 * FAT can skip entries when its directory changes under an open readdir, so a folder is
 * emptied in rounds: open, read up to DEL_BATCH names, close, delete them, again. Whatever
 * stays (a refused unlink, a folder too deep, a name too long for the path) stays where it was
 * in the directory, ahead of the names not yet read, so the next round skips exactly that many
 * — each one is counted in kept once, when it is judged, and never read as work again. Only one
 * directory is ever open (FAT's open-file table is small), and the lock is never held across a
 * recursion. */
#define TREE_NAMES_B 256u                 /* one round's names, packed with their NULs */

typedef struct {
    char path[ORB_PHOTO_TREE_PATH_MAX];   /* the one buffer: grown on the way down, cut back */
    const orb_photo_tree_lock_t *lk;
    uint32_t removed, kept;
} tree_del_t;

/* One round's read of d->path: past the `skip` entries that stayed, up to DEL_BATCH names into
 * `names` (packed). A name that cannot fit the path buffer is not work: it is counted kept here,
 * and *stays grows so no later round reads it again. Returns the names taken, -1 when the folder
 * would not open. */
static int tree_round(tree_del_t *d, size_t len, uint32_t skip, char *names, uint32_t *stays)
{
    d->lk->lock();
    DIR *dir = opendir(d->path);
    if (dir == NULL) { d->lk->unlock(); return -1; }
    uint32_t seen = 0, used = 0;
    int taken = 0;
    struct dirent *de;
    while (taken < (int)ORB_PHOTO_TREE_DEL_BATCH && (de = readdir(dir)) != NULL) {
        const char *nm = de->d_name;
        if (strcmp(nm, ".") == 0 || strcmp(nm, "..") == 0) continue;
        if (seen++ < skip) continue;                  /* stayed in an earlier round */
        const size_t nl = strlen(nm);
        if (len + 1 + nl >= sizeof d->path) {         /* no room for its path: it stays */
            d->kept++;
            (*stays)++;
            continue;
        }
        if (used + nl + 1 > TREE_NAMES_B) break;      /* the round is full: the next one reads it */
        memcpy(names + used, nm, nl + 1);
        used += (uint32_t)nl + 1;
        taken++;
    }
    closedir(dir);
    d->lk->unlock();
    return taken;
}

/* Empty the folder at d->path (len bytes), `depth` levels below the tree's root. true when it
 * holds nothing afterwards, which is what lets the caller remove it. */
static bool tree_empty(tree_del_t *d, size_t len, unsigned depth)
{
    char names[TREE_NAMES_B];
    uint32_t stays = 0;
    for (;;) {
        const uint32_t before = stays;
        const int n = tree_round(d, len, stays, names, &stays);
        if (n < 0) { d->kept++; return false; }      /* would not open: it stays, counted once */
        if (n == 0 && stays == before) break;        /* nothing new read: the folder is done */
        const char *nm = names;
        for (int i = 0; i < n; i++, nm += strlen(nm) + 1) {
            const size_t nl = strlen(nm);
            d->path[len] = '/';
            memcpy(d->path + len + 1, nm, nl + 1);
            struct stat st;
            d->lk->lock();
            const int sr = TREE_LSTAT(d->path, &st);
            const int se = errno;                     /* before the unlock can touch it */
            d->lk->unlock();
            bool gone = false;
            if (sr != 0) {
                gone = se == ENOENT;                  /* vanished under us: nothing to do */
                if (!gone) d->kept++;                 /* unreadable: it stays, counted once */
            } else if (S_ISDIR(st.st_mode)) {
                if (depth + 1 > ORB_PHOTO_TREE_DEL_DEPTH) {
                    d->kept++;                        /* too deep: it and everything in it stay */
                } else if (tree_empty(d, len + 1 + nl, depth + 1)) {
                    d->lk->lock();
                    gone = rmdir(d->path) == 0;
                    d->lk->unlock();
                    if (gone) d->removed++;
                    else d->kept++;                   /* empty, and the card refused it */
                }                                     /* else: its contents are what was kept */
            } else {
                d->lk->lock();
                gone = unlink(d->path) == 0;          /* a link goes itself, never its target */
                d->lk->unlock();
                if (gone) d->removed++;
                else d->kept++;
            }
            if (!gone) stays++;
            d->path[len] = '\0';
        }
    }
    return stays == 0;
}

int orb_photo_tree_delete(const char *prefix, const char *slug, const orb_photo_tree_lock_t *lk,
                          uint32_t *removed, uint32_t *kept)
{
    if (removed != NULL) *removed = 0;
    if (kept != NULL) *kept = 0;
    if (prefix == NULL || lk == NULL || lk->lock == NULL || lk->unlock == NULL ||
        removed == NULL || kept == NULL)
        return -1;
    char dir[ORB_PHOTO_TREE_DIR_MAX];
    if (!orb_photo_tree_dir(dir, sizeof dir, slug, ORB_PHOTO_TREE_ORIGINALS))
        return -1;                                    /* the slug rule: the boundary */
    tree_del_t d;
    d.lk = lk;
    d.removed = d.kept = 0;
    const int n = snprintf(d.path, sizeof d.path, "%s%s", prefix, dir);
    if (n < 0 || (size_t)n >= sizeof d.path) return -1;

    struct stat st;
    lk->lock();
    const int sr = TREE_LSTAT(d.path, &st);
    const int se = errno;
    lk->unlock();
    if (sr != 0) return se == ENOENT ? -2 : -3;
    if (!S_ISDIR(st.st_mode)) return -3;              /* a file, or a link: not a folder to walk */
    lk->lock();
    DIR *probe = opendir(d.path);
    if (probe != NULL) closedir(probe);
    lk->unlock();
    if (probe == NULL) return -3;                     /* the folder itself would not open */

    const bool empty = tree_empty(&d, (size_t)n, 0);
    bool gone = false;
    if (empty) {
        lk->lock();
        gone = rmdir(d.path) == 0;
        lk->unlock();
        if (gone) d.removed++;
        else d.kept++;
    }
    *removed = d.removed;
    *kept = d.kept;
    return gone ? 0 : 1;
}

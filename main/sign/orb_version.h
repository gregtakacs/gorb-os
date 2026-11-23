/* orb_version.h — the one version order (docs/signing.md §5, ruling 56).
 *
 * The same rule the hub's Go code keeps (tools/orb-manager/internal/firmware/
 * version.go): only a strictly newer stamp installs without asking; the
 * identical string is refused; anything else needs the knob. The grammar here
 * is the semver-flavoured one docs/signing.md names, at most 31 bytes so one
 * stamp fits esp_app_desc_t.version and an .orbapp header's version field:
 *
 *   v<MAJOR>.<MINOR>.<PATCH>[-<pre>][+<build>]
 *
 * each number `0` or 1-5 digits without a leading zero; pre-release identifiers
 * dot-separated, numeric (no leading zero) or alphanumeric [0-9A-Za-z-], none
 * empty; build identifiers dot-separated [0-9A-Za-z-]+, ignored by the order.
 */
#ifndef ORB_VERSION_H
#define ORB_VERSION_H

typedef enum {
    ORB_VER_NEWER = 1,      /* installs without asking */
    ORB_VER_IDENTICAL = 2,  /* the same string: refused, bump the version */
    ORB_VER_ASK = 3         /* older, a differently-built same release, or no parse: the knob */
} orb_ver_order_t;

/* installed -> incoming, docs/signing.md §5. Identical = byte-equal AND non-empty. */
orb_ver_order_t orb_version_order(const char *installed, const char *incoming);

/* Semver precedence of two parseable stamps: 0 ok with *cmp in {-1,0,1};
 * -1 if either does not parse. */
int orb_version_cmp(const char *a, const char *b, int *cmp);

#endif /* ORB_VERSION_H */

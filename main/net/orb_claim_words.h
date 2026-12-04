#pragma once
/**
 * orb_claim_words — the words the cable claim puts on the glass (O4: the takeover card;
 * orb-os-net docs/specs/o4-ownership-design.md §1.3, gorb-os docs/specs/o4-takeover-design.md).
 * The firmware's C has no words file of its own yet; the claim's glass words live here so the
 * code spells none of them. K1's card limits apply (orb_confirm.h): a title of at most
 * ORB_CONFIRM_TITLE_MAX (15) characters, a body of at most ORB_CONFIRM_BODY_MAX (160), ASCII.
 */

/* The takeover card: a press moves the orb to the account at the cable; a turn keeps it. */
#define ORB_CLAIM_W_TAKEOVER_TITLE "Move this orb?"
#define ORB_CLAIM_W_TAKEOVER_BODY \
    "It belongs to another account. Press to move it to the account setting it up over USB; " \
    "its themes, places and home are removed. Turn to keep it."

/* BF §3 (docs/specs/bf-v191-bench-fixes-firmware.md §3.2): the card a linked orb raises before a
 * cable claim calls the site. A press lets the code go (and, if the site then offers a takeover,
 * that same press is its yes); a turn keeps the orb as it is. */
#define ORB_CLAIM_W_CONFIRM_TITLE "Link this orb?"
#define ORB_CLAIM_W_CONFIRM_BODY \
    "It is linked to an account. Press to let the computer on the USB cable link it (if that is " \
    "another account, its themes are removed). Turn to keep it as it is."

/* The cable claim's row on the LINK page (orb_claim_describe; BF §3: the SET UP OVER USB page
 * is gone, so its words row lives there). */
#define ORB_CLAIM_W_D_CALLING    "linking to the site..."
#define ORB_CLAIM_W_D_CONFIRMING "USB setup: confirm on the card"
#define ORB_CLAIM_W_D_HELD       "setup received; waiting for Wi-Fi"
#define ORB_CLAIM_W_D_LAST       "last try: %s"                 /* the claim's word */
#define ORB_CLAIM_W_D_LINKED     "linked to %s"                 /* the host */
#define ORB_CLAIM_W_D_NONE       "not linked to a site"

/* ---- WL: Settings -> LINK TO ACCOUNT (docs/specs/wl-wifi-link-firmware.md §1, §4, §5) ------
 * The two cards keep K1's limits for the longest values the site can send: an account of 25
 * ("@" + a 24-character handle) and an origin of 63 bytes ({h} is its host and port). {a} and
 * {h} are filled by orb_link_core_card, never by printf. */

/* The card that names the account before anything is claimed: a press links, a turn refuses. */
#define ORB_LINK_W_ASK_TITLE "Link this orb?"
#define ORB_LINK_W_ASK_BODY  "To {a} on {h}. Press to link it; turn to refuse."
#define ORB_LINK_W_NOHANDLE  "the account that entered the code"

/* O4's card on this road (an orb another account owns): the account, not "over USB". */
#define ORB_LINK_W_TAKEOVER_BODY \
    "It belongs to another account. Press to move it to {a}; its themes, places and home are " \
    "removed. Turn to keep it."

/* The page. */
#define ORB_LINK_W_PAGE      "LINK TO ACCOUNT"
#define ORB_LINK_W_HINT      "push: link this orb to your account"
#define ORB_LINK_W_HINT_CODE "enter the code on the site"
#define ORB_LINK_W_IDLE      "press for a code"
#define ORB_LINK_W_STARTING  "getting a code..."
#define ORB_LINK_W_SHOWING   "%s - press to stop"            /* the code */
#define ORB_LINK_W_SHOWING_HID "code %s - turn to show it"   /* the QR rested (burn-in) */
#define ORB_LINK_W_ASKING    "confirm on the card"
#define ORB_LINK_W_CLAIMING  "linking..."
#define ORB_LINK_W_LINKED_TO "linked to %s"                  /* the host */
#define ORB_LINK_W_LINKS_TO  "not linked - links to %s"      /* the host */
#define ORB_LINK_W_NO_SITE   "no site is set in this build"
#define ORB_LINK_W_TYPE      "%s   id %s"                    /* the address to type, the id's tail */

/* SM, the site move (docs/specs/sm-site-move-firmware.md §4): the page's header while a
 * moved link runs — the code, its QR and the stop press are the page's own, unchanged. */
#define ORB_LINK_W_MOVE_TO   "Moving to %s"                  /* the host */

/* BF §16: a move that did not happen, a notice on the glass for ORB_LINK_NOTICE_MS (K1's card:
 * title <= 15, body <= 160 printable ASCII). The body names site B's host, why, the orb's name and
 * site A's host; the short one drops the last two when the long one does not fit. */
#define ORB_LINK_NOTICE_MS         8000
#define ORB_LINK_W_M_FAILED_TITLE  "Move failed"
#define ORB_LINK_W_M_FAILED_BODY   "Couldn't move to %s: %s. %s stays with %s."
#define ORB_LINK_W_M_FAILED_SHORT  "Couldn't move to %s: %s."
#define ORB_LINK_W_M_REDIRECT      "it sent the orb to a sign-in page"
#define ORB_LINK_W_M_THIS_ORB      "This orb"

/* BF §12: the line an owner change puts on the glass when it signed paired devices out. */
#define ORB_CLAIM_W_SIGNED_OUT_TITLE "New owner"
#define ORB_CLAIM_W_SIGNED_OUT_BODY  "This orb is linked to its new owner. Phones and computers paired before are signed out."

/* The last result, by the link's (or the claim's) word. */
#define ORB_LINK_W_R_OK            "linked"
#define ORB_LINK_W_R_NO_WIFI       "not on Wi-Fi: join a network first"
#define ORB_LINK_W_R_NO_INTERNET   "can't reach the site"
#define ORB_LINK_W_R_TLS           "the site's certificate was refused"
#define ORB_LINK_W_R_REDIRECT      "the site sent the orb to a sign-in page"   /* BF §16 */
#define ORB_LINK_W_R_SERVER        "the site gave a broken answer"
#define ORB_LINK_W_R_REFUSED       "the site refused the request"
#define ORB_LINK_W_R_BUSY          "the site is busy; try again soon"
#define ORB_LINK_W_R_EXPIRED       "the code expired; press for a new one"
#define ORB_LINK_W_R_DECLINED      "declined on the site"
#define ORB_LINK_W_R_NOT_CONFIRMED "not confirmed on the orb"
#define ORB_LINK_W_R_OWNED         "belongs to another account"
#define ORB_LINK_W_R_LIMIT         "that account holds 20 orbs"
#define ORB_LINK_W_R_ORB_ERROR     "the orb couldn't finish; restart it"
#define ORB_LINK_W_R_STOPPED       "stopped"
#define ORB_LINK_W_R_OTHER         "didn't link (%s)"            /* any other claim word */

/* ---- BF v1.9.1 (docs/specs/bf-v191-bench-fixes-firmware.md): the glass's notes and the link
 * pill. The notes are plain cards (orb_link_badge_note), ASCII, at most 160 bytes; the pill is
 * at most 23. {n} is the design's name as orb_studio_core_glass_name cleaned it. */

/* §7.2: a delivery is arriving (one with its name, one without, several) */
#define ORB_STUDIO_W_ARRIVING      "Arriving: %s"
#define ORB_STUDIO_W_ARRIVING_ANON "A design is arriving"
#define ORB_STUDIO_W_ARRIVING_N    "Arriving: %d designs"
/* v1.9.16 bench round 2 (step 11, R1b): an app is announced as an app, firmware as firmware,
 * and a batch that is not all designs is counted as what it is */
#define ORB_STUDIO_W_ARRIVING_APP     "An app is arriving"
#define ORB_STUDIO_W_ARRIVING_FW      "New firmware is arriving"
#define ORB_STUDIO_W_ARRIVING_N_APPS  "Arriving: %d apps"
#define ORB_STUDIO_W_ARRIVING_N_MIXED "Arriving: %d things"
/* the pill while it downloads: "receiving", "receiving 43%", "receiving 1/3 43%" */
#define ORB_STUDIO_W_PILL_RECV     "receiving"

/* §13: the seed on the glass while it runs, and when three boots could not get it.
 * v1916 (app-platform-plan §72): a seed that brings the site's default apps says so; the clock's
 * own word keeps its bytes for a seed that is the pair alone, as it always did. */
#define ORB_STUDIO_W_SEED_GETTING  "Getting the clock... %d/%d"
#define ORB_STUDIO_W_SEED_GETTING_APPS "Getting apps and themes... %d/%d"
#define ORB_STUDIO_W_SEED_GAVE_UP  "Couldn't get the clock: install it from Orb Manager"
/* v1916-seed-3: the same give-up for an order that carried the cable's app list too */
#define ORB_STUDIO_W_SEED_GAVE_UP_APPS "Couldn't get the starter apps: install them from Orb Manager"

/* ---- v1.9.8 (owner, 2026-11-28): the empty orb's landing (orb_empty_core). An orb with no app
 * to show no longer lands on a bare SETTINGS title that does nothing: it says what it is waiting
 * for. Titles at most 32 bytes (the landing's 28 px face), bodies at most 120, ASCII. */
#define ORB_EMPTY_W_GETTING_TITLE  "Getting your designs"
#define ORB_EMPTY_W_ASKING         "Asking Orb Studio for your designs."
#define ORB_EMPTY_W_ARRIVING_STEP  "Arriving from Orb Studio: %d of %d"
#define ORB_EMPTY_W_ARRIVING_RECV  "Arriving from Orb Studio: %s"      /* the pill's "receiving 1/3 43%" */
#define ORB_EMPTY_W_NO_WIFI        "Joining Wi-Fi, then asking Orb Studio."
#define ORB_EMPTY_W_SLOW           "Orb Studio hasn't answered yet, trying again."
#define ORB_EMPTY_W_TROUBLE        "Orb Studio: %s. Trying again."      /* the session's or the seed's why */
#define ORB_EMPTY_W_NOTHING_TITLE  "Nothing to show yet"
#define ORB_EMPTY_W_INSTALL        "Install an app with Orb Manager, the SD card, or link me at %s/setup"
#define ORB_EMPTY_W_INSTALL_NOSITE "Install an app with Orb Manager or the SD card."
#define ORB_EMPTY_W_HINT           "push for settings"
#define ORB_EMPTY_W_SETUP          "Connect me to Wi-Fi"   /* the set-up screen, under its hotspot code */
/* v1.9.17: the set-up screen once the orb holds a lease (orb_net_setup_joined): the code leaves the
 * glass, the title says it joined, the network's name sits under it, and the small line says
 * what happens next: the restart (a cable setup, or nobody left on the hotspot) or the phone's
 * page, which still needs the hotspot until its Done. */
#define ORB_SETUP_W_JOINED         "Wi-Fi joined"
#define ORB_SETUP_W_RESTARTING     "Restarting now"
#define ORB_SETUP_W_ON_PHONE       "Finish on your phone"
#define ORB_EMPTY_W_WHY_NETWORK    "the site did not answer"           /* orb_studio_trouble's two */
#define ORB_EMPTY_W_WHY_REFUSED    "the site refused it"

/* §8.4: a held (unsigned) app on the glass, once a boot and on a refused switch to it. {%s} the
 * app's title (cleaned), twice; the second form adds how many more are held. */
#define ORB_APP_W_HELD      "%s can't start: it isn't signed. Turn on Developer Mode to run it, or install the signed %s from Orb Manager or the site."
#define ORB_APP_W_HELD_MORE "%s can't start: it isn't signed (+%d more). Turn on Developer Mode to run it, or install the signed %s from Orb Manager or the site."

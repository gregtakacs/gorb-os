/* words.h: every word the news app puts on the glass, in English (docs/news-app.md §6).
 * The settings' labels and help are app.json's; nothing else in the app spells a word.
 * Plain ASCII only: the system faces and the folding in text.c carry nothing else. */
#pragma once

#define W_TITLE          "News"
#define W_FETCHING       "Fetching the news..."
#define W_NO_PICKS_1     "No feeds picked"
#define W_NO_PICKS_2     "Pick publishers and topics in this app's settings"
#define W_NO_FEED_1      "No feed for these picks"
#define W_NO_FEED_2      "Add a publisher or a topic in this app's settings"
#define W_EMPTY          "No stories in these feeds yet"

/* Why nothing could be read, as the empty screen says it (what, then what happens next). */
#define W_WHY_OFFLINE    "Can't reach the news"
#define W_WHY_OFFLINE_2  "Check the orb's Wi-Fi. Trying again soon."
#define W_WHY_FAILED     "The feeds did not answer"
#define W_WHY_FAILED_2   "Trying again soon"

/* One feed's trouble, as "<feed>: <why>" on the footer and the empty screen. */
#define W_P_OFFLINE      "no connection"
#define W_P_TOO_BIG      "too big to read"
#define W_P_MOVED        "feed has moved"
#define W_P_GONE         "feed not found"
#define W_P_REFUSED      "refused, resting"
#define W_P_SERVER       "server error"
#define W_P_NOT_FEED     "not a news feed"
#define W_P_NO_ROOM      "orb is busy"

#define W_UPDATED        "Updated %s"           /* a time of day, the orb's format */
#define W_FEEDS_FAILING  "%s, %d feeds not read"  /* the time alone, the footer is narrow */
#define W_FEED_FAILING   "%s, 1 feed not read"
#define W_N_FEEDS_FAILING "%d feeds not read"   /* the same, before the clock has synced */
#define W_META           "%s, %s"               /* "BBC, 12 min ago" */
#define W_COUNT          "%d of %d"             /* the story's place on the summary card */

/* The topics, as a feed's trouble names it ("BBC World: too big to read"); app.json's
 * "topics" choices say the same to the settings. */
#define W_TOPIC_0        "Top stories"
#define W_TOPIC_1        "World"
#define W_TOPIC_2        "Sport"
#define W_TOPIC_3        "Science"
#define W_TOPIC_4        "Technology"
#define W_TOPIC_5        "Business"
#define W_TOPIC_6        "Space"

#define W_AGE_NOW        "just now"
#define W_AGE_MIN        "%d min ago"
#define W_AGE_HOUR       "%d h ago"
#define W_AGE_DAY        "%d d ago"

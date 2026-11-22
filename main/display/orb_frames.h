/* orb_frames.h — GET /api/v1/debug/frames, the display's frame intervals over a window
 * (orb_frames_core.h has the maths and the contract).
 *
 * Cost when not measuring: display.c's commit calls orb_frames_stamp, which reads one PSRAM
 * byte and returns. Nothing is allocated until a window starts: the intervals live in a PSRAM
 * block sized for the window (orb_frames_cap_for), freed when the window is read back. All
 * state is EXT_RAM_BSS, so internal RAM does not grow.
 *
 * The httpd task never waits out the window: a start answers at once and the caller polls
 * (the door's answer says when). One window at a time; a start while one runs is refused. */
#ifndef ORB_FRAMES_H
#define ORB_FRAMES_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

extern volatile uint8_t orb_frames_on;   /* PSRAM: 1 only while a window records */
void orb_frames_stamp_(int64_t t_us);

/** A frame went to the panel at t_us (esp_timer). Called by the display task alone. */
static inline void orb_frames_stamp(int64_t t_us)
{
    if (orb_frames_on) orb_frames_stamp_(t_us);
}

typedef enum { ORB_FRAMES_STARTED = 0, ORB_FRAMES_BUSY = 1, ORB_FRAMES_NOMEM = 2 } orb_frames_start_t;

/** Start a window of ms (already capped). Writes the door's JSON answer into b. */
orb_frames_start_t orb_frames_start(uint32_t ms, bool capped, char *b, size_t n);
/** The poll: running (left_ms), done (the numbers; re-readable until the next start), or
 *  idle (no window since boot). Closes a window that is due and frees its samples. */
void orb_frames_poll(char *b, size_t n);

#ifdef __cplusplus
}
#endif
#endif

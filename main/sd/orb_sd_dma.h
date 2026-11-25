#pragma once
/* The card's own DMA memory (orb_sd_dma.c): the SD stack's internal-DMA asks are
 * served from a fixed private arena while a task holds the card lock, so the card
 * never borrows the display's tile ring or churns the shared pool. */
#include <stdbool.h>
#include <stdint.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

/** Fund the arena if it is not yet: true when the card's asks have it. Called by
 *  orb_sd_lock on every take; only the first that succeeds allocates. */
bool orb_sd_dma_ready(void);

/** The card lock's current holder: recorded for the lock's own bookkeeping only.
 *  Since BF10 §10 fix 4 the arena does NOT gate on it — every task's card-shaped
 *  internal-DMA ask up to ORB_SD_DMA_MAX_ASK is served, under the arena's mutex.
 *  orb_sd_lock sets the holder, orb_sd_unlock clears it (NULL). */
void orb_sd_dma_owner(TaskHandle_t t);

/** For /api/v1/status: bytes free now, the low-water mark, and asks that fell
 *  through to the shared pool because the arena was full. */
void orb_sd_dma_stats(uint32_t *free_b, uint32_t *min_b, uint32_t *falls);

/* v192 §8 — the fall-through coalescer's readout. A source is one (task name,
 * size bucket) pair; the first fall of a source logs the verbatim line, later
 * ones fold into one summary line per ORB_SD_DMA_FALL_WINDOW_US. */
#define ORB_SD_DMA_FALL_BUCKETS      2   /* 0 = arena busy, 1 = too big */
#define ORB_SD_DMA_FALL_TASK_MAX     24  /* the row key's cap, mirrors the .c's */

typedef struct {
    char     name[ORB_SD_DMA_FALL_TASK_MAX + 1]; /* "" = a folded bucket's row */
    uint32_t total;      /* falls this source counted */
    uint32_t pending;    /* ... not yet carried by a line */
    uint8_t  bucket;     /* ORB_SD_DMA_FALL_BUCKETS index */
} orb_sd_dma_fall_row_out_t;

typedef struct {
    uint32_t logged;     /* fall lines that actually went out */
    uint32_t unshown;    /* falls with the flash cache off: nothing could print */
    uint32_t owed;       /* falls counted but not yet named by a line (folded rows) */
    uint32_t lost;       /* ... past what a saturating row can carry */
    uint32_t folded;     /* falls in rows that left the live table */
    uint32_t live;       /* live source rows now held */
    uint32_t rows_shown; /* rows written to the caller's array */
    uint32_t live_total[ORB_SD_DMA_FALL_BUCKETS];   /* live rows' falls, by bucket */
    uint32_t live_pending[ORB_SD_DMA_FALL_BUCKETS]; /* ... owed a line, by bucket */
} orb_sd_dma_fall_stats_t;

/** Snapshot of the coalescer, for the log door's `# sd:` line. `rows`, if given,
 *  takes up to `cap` rows: the live sources in table order, then one row per
 *  folded bucket (name ""). Reads under the arena's mutex; safe anywhere the
 *  arena stats are. */
void orb_sd_dma_fall_stats(orb_sd_dma_fall_stats_t *st,
                           orb_sd_dma_fall_row_out_t *rows, uint32_t cap);

/** The whole `# sd:` door readout as one rendering: the ledger line, then a row
 *  per live source and per folded bucket. 0 with nothing written while no fall
 *  has been counted, or when `cap` cannot hold the whole readout. The log door
 *  calls it through a weak seam (orb_net.c, v192 §8); declared here so the SD
 *  module owns the wording, and absent is a legal answer. */
int orb_sd_dma_fall_line(char *out, int cap);

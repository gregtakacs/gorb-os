/* orb_photo_http.h — the gallery's ten routes, on the page registry (gal3 design §6,
 * gal5 design §3.4, gal7-4 §2).
 *
 * The routes read the worker's index and the cache; the write half receives the page's
 * uploads, saves a crop and removes photos, and the state and settings rows carry the
 * slideshow's panel (ruling 26). The ten rows live in a table inside the .c
 * file and go to orb_page_routes_add_cap() for the photos permission (plan §71.4): every
 * installed app holding it has them under its own slug, and each one works on that app's own
 * tree only. orb_photo_http_init() is
 * the only line of this file orb_net.c calls, and it runs there inside the server's start,
 * after orb_page_init() and before the registry is sealed. G5's gate — the per-boot page
 * token, an Origin absent or null, the CORS headers — therefore runs before every handler
 * here, and nothing below sets or reads a CORS header, an Origin or X-Orb-Page. */

#pragma once

#include "esp_err.h"

/* Hand the gallery's routes to the page registry. ESP_OK when the table went up whole,
 * orb_page_routes_add's own error otherwise — logged with the slug before it is returned.
 * A build without CONFIG_ORB_SD_ENABLE registers none and answers ESP_OK: no card, no
 * gallery to serve, and the boot ladder must not hear about it. */
esp_err_t orb_photo_http_init(void);

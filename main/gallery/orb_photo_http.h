/* orb_photo_http.h — the gallery's four GET routes (gal3 design §6).

 * The routes read the worker's index and the cache only; nothing here converts, deletes,
 * renames or writes. The four rows live in a table inside the .c file and are registered on
 * the running httpd server by orb_photo_http_register(); the registration call sits in
 * orb_net.c — the only lines of that file step 4 touches. */

#pragma once

#include "esp_err.h"
#include "esp_http_server.h"

/* Register the gallery's four GET routes on the server orb_net started.
 * ESP_OK when all four are on the table, the failure of the first one that was not
 * registered otherwise — logged with the route's uri and the method set. */
esp_err_t orb_photo_http_register(httpd_handle_t server);

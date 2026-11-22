#!/bin/sh
# Run the site's own reader (orb-os-net sh1-site: src/lib/zip.ts readZip and
# src/lib/runtime-bundle.ts verifyRuntimesZip) over a built orb-runtimes-<tag>.zip, in node:24.
#   sh docs/specs/sh1-site-reader.sh <site checkout> <zip> <tag> [<node_modules dir>]
# (the node_modules dir defaults to the checkout's own; any npm-installed copy of the site works)
# Prints ACCEPTED with what the site would record, then that a wrong tag and a flipped byte
# are refused. Exit 0 only when the zip is accepted and both are refused.
set -eu
site=$(cd "$1" && pwd); zip=$(cd "$(dirname "$2")" && pwd)/$(basename "$2"); tag=$3
mods=$(cd "${4:-$site/node_modules}" && pwd)
here=$(cd "$(dirname "$0")" && pwd)
docker run --rm -v "$site:/site:ro" -v "$mods:/site/node_modules:ro" -v "$here/sh1-site-reader.ts:/h/check.ts:ro" \
  -v "$zip:/z/$(basename "$zip"):ro" -w /site node:24 \
  /site/node_modules/.bin/tsx /h/check.ts "/z/$(basename "$zip")" "$tag"

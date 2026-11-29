//go:build !orbpack

package firmware

import _ "embed"

// The hub's built-in firmware bundle. It is a build output, never committed
// (docs/specs/release-flow-design.md §4): `make -C tools/orb-manager firmware` packs it from an
// idf.py build, `make embeds` fills it otherwise, and a release embeds its own CI build.
//
//go:embed bundle/orb-firmware.zip
var embedded []byte

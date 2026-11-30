//go:build orbpack

package firmware

// Built with -tags orbpack (cmd/orbpack, the tool that writes bundle/orb-firmware.zip), the
// package carries no built-in bundle: the packer must build before the file it writes exists,
// and it never reads the built-in one. BuiltIn() then answers that no firmware is compiled in.
var embedded []byte

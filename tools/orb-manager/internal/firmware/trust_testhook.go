package firmware

import "testing"

// TrustKeyForTest adds a key id to the trusted release keys until the returned restore
// runs, so a test outside this package (the hub's handler tests) can sign its own fixture
// firmware with a TEST-ONLY key and see the release verdict. The bundle a dev or CI build
// embeds is its own unsigned firmware (docs/specs/release-flow-design.md §4), so a release
// verdict can only be exercised with a fixture key. It panics outside a test binary
// (testing.Testing), so no hub binary can ever widen its trust with it, and it refuses a
// key that is already trusted.
func TrustKeyForTest(id, name string) (restore func()) {
	if !testing.Testing() {
		panic("firmware: TrustKeyForTest called outside a test binary")
	}
	if _, ok := trustedKeyIDs[id]; ok {
		panic("firmware: the fixture key " + id + " is already trusted")
	}
	trustedKeyIDs[id] = name
	return func() { delete(trustedKeyIDs, id) }
}

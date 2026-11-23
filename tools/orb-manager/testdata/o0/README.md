# `testdata/o0` — release-file fixtures

Committed bundles for the reader tests, regenerated with:

```
go run testdata/o0/gen_fixtures.go testdata/o0/gen_fixtures_base.go
```

Every zip is a real, readable bundle — hostile or benign at the file level, never
corrupt. `gen_fixtures_base.go` builds `valid-release.zip` (the baseline a hub accepts:
absent `flash.json` stays legal, and this one carries the generator's own output, so it
round-trips); `gen_fixtures.go` patches that one file to make the rest.

| Fixture | Hostility | Pinned by |
| --- | --- | --- |
| `valid-release.zip` | none — accepted, plans projected; base for patch-in tests | `TestReleasePlanProjectsFixtureBundle` |
| `test-format-absent.zip` | no `format` key | `TestFlashJSONReadRefusesMissingFormat` |
| `test-format-string.zip` | `"format": "1"` | `TestFlashJSONReadRefusesFormatNotNumber` |
| `test-format-unknown.zip` | `"format": 2` | `TestFlashJSONReadRefusesFormatBump` |
| `test-dup-keys.zip` | `format` twice, disagreeing | `TestFlashJSONReadRefusesDuplicateFields` |
| `test-huge-numbers.zip` | `1e400` size, 20-digit offset | `TestFlashJSONReadRefusesHugeNumbers` |
| `test-digest-mismatch.zip` | sha256 one hex digit off | `TestFlashJSONReadRefusesDigestMismatch` |
| `test-flash-past-size.zip` | app ends past the declared 16 MB | `TestFlashJSONReadRefusesPastDeclaredSize` |
| `test-full-no-erase.zip` | full plan erases `none` | `TestFlashJSONReadRefusesEraseClaims` |
| `test-erase-wrong.zip` | update plan erases the chip | `TestFlashJSONReadRefusesEraseClaims` |
| `test-plan-images-empty.zip` | a plan that writes nothing | `TestFlashJSONReadRefusesEmptyPlans` |
| `test-unknown-fields-ok.zip` | unknown keys in plans | `TestFlashJSONReadAcceptsUnknownFields` |
| `zip-slip-dotdot.zip` | member path `../escape.bin` | `TestFlashJSONReadZipSlip` |
| `zip-bomb.zip` | declared size past the cap | `TestFlashJSONReadZipBomb` |

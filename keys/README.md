# keys/ — the public keys this orb trusts (docs/signing.md §1)

What goes here: **public keys only**, as PEM `PUBLIC KEY` (SubjectPublicKeyInfo) files,
in the three role directories:

    keys/release/*.pem   RSA-3072 with e = 65537 — firmware images and sha256sums.txt
    keys/app/*.pem       P-256                   — apps the site puts live
    keys/fleet/*.pem     P-256                   — move orders (nothing reads them yet)

Rules the tool holds you to (`python3 tools/make_trusted_keys.py --check` is a build
gate; a malformed list is a build failure, never a smaller list):

- at most **two** keys per role: the current one and the next one;
- exactly one PEM public key block per file, the right algorithm and size for its role;
- no private key ever — `make_trusted_keys.py` names the file and refuses;
- no duplicate key anywhere (same public key in two roles counts);
- no files outside `release/`, `app/`, `fleet/` except this README and `.gitkeep`.

**Rotating a key:** add the next public key to `keys/<role>/` (that is the whole
change); later releases sign with it; a later release deletes the old file.
`tools/make_trusted_keys.py` regenerates `main/sign/orb_trusted_keys.c` from this
directory — run `make trusted-keys` after any change here and commit both.

**Test keys must never be copied here.** The keys under `tests/fixtures/keys/` are all
named `TEST-ONLY-*`, and `make_trusted_keys.py --release-check` (k1-5's release gate)
refuses any release whose `release` role is empty or holds a key id that appears under
`tests/fixtures/keys/`.

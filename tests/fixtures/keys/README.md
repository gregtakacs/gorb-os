# tests/fixtures/keys — TEST keys, never trusted in a release

Every key here is a **test** key. Its file names all start `TEST-ONLY-`, and
`tools/make_trusted_keys.py --release-check` refuses a release whose trusted list holds
any key id found under this directory (`docs/signing.md` §1). Never copy these into
`keys/`, never sign a release artifact with them.

Layout (`private/` is the private half; `trusted/` and `a-only/` are public SPKI PEMs
in the shape a `--keys-dir` takes):

    private/TEST-ONLY-release-a.pem         RSA-3072 e=65537  — the current release key
    private/TEST-ONLY-release-b.pem         RSA-3072          — the "next" release key
    private/TEST-ONLY-untrusted-release.pem RSA-3072          — trusted by no orb
    private/TEST-ONLY-app-a.pem             P-256  — the current app key
    private/TEST-ONLY-app-b.pem             P-256  — the "next" app key
    private/TEST-ONLY-untrusted-app.pem     P-256
    private/TEST-ONLY-fleet-a.pem           P-256
    trusted/{release,app,fleet}/            the "trusted" list: a+b, a+b, fleet-a
    a-only/{release,app}/                   a rotation list holding only the *a* keys

Made once (the committed files are the answer; re-running makes different keys and
breaks every vector in `tests/fixtures/k1/`):

    from cryptography.hazmat.primitives.asymmetric import rsa, ec
    rsa.generate_private_key(public_exponent=65537, key_size=3072)  # release, untrusted-release
    ec.generate_private_key(ec.SECP256R1())                         # the P-256 six
    # private halves as PKCS8 PEM (unencrypted) under private/,
    # public halves as SubjectPublicKeyInfo PEM under trusted/<role>/ and a-only/<role>/

# Build your first orb app

This guide takes you from an empty folder to an app that is published on the Orb Studio
site. It uses only the SDK. When you want the full detail of any step, the reference is
[README.md](README.md) in this same folder.

## What an orb app is

An orb app is a small program in C, compiled to WebAssembly, that runs on the orb inside
the OS's interpreter. It ships as one `.orbapp` container file. The code is the app and
nothing else: the look of the dial comes from themes, which are separate files an app can
draw with, and an app can only use what it asks for. It lists its capabilities (caps, such
as `net`, `location` or `sound`) in its manifest, the owner approves them when they
install it, and the OS refuses any call the app did not declare. The full list of calls and
what each cap unlocks is in [SDK-REFERENCE.md](SDK-REFERENCE.md).

## 1. Install the SDK

You need these tools:

- `python3` and `make`
- `curl` and `tar`
- `clang` with `lld` (it provides `wasm-ld`). The SDK compiles with clang for `wasm32`.
  If your clang has another name, set `ORB_CLANG` to it.
- Node 18 or newer and Chromium, only for `check-migrations`, which matters once your
  app has a theme editor. A first app does not need them.

On Debian or Ubuntu: `sudo apt install clang lld make curl python3`. On macOS:
`brew install llvm lld`, then `export ORB_CLANG=$(brew --prefix llvm)/bin/clang`. On
Windows, use WSL.

Download the SDK from a gorb-os release. Each release attaches
`orb-sdk-<version>.tar.gz`. Replace `<version>` with the release you want, for example
`v1.9.13-2`:

```sh
curl -fsSL https://github.com/gregtakacs/gorb-os/releases/download/<version>/orb-sdk-<version>.tar.gz | tar -xz
python3 orb-sdk-<version>/orbsdk.py --help
```

## 2. Start from the template

```sh
python3 orb-sdk-<version>/orbsdk.py new myapp --title "My App"
cd myapp
```

`new` copies the template into `myapp/`. The slug (the app's id) comes from the folder
name. Pass `--slug` to choose it yourself. A slug is lowercase letters, digits and `_`,
at most 23 characters.

The files that matter:

| File | What it is |
|---|---|
| `app.json` | the manifest: slug, title, caps, settings, beat |
| `main.c` | the app. Every `.c` file at the top level is compiled |
| `version.txt` | the app's release, `vMAJOR.MINOR.PATCH`. Raise it whenever the bytes change |
| `sdk.txt` | the gorb-os release whose SDK this app builds against |
| `Makefile` | fetches that SDK into `.sdk/` and builds with it |
| `.github/workflows/build.yml` | CI: builds on every push, releases on a tag |

`main.c` is a working hello world. It shows a number you change with the knob, saves it
on a press, and shows the time. It has the entry points every app has: `orb_init`,
`orb_show`, `orb_tick` and `orb_input`. Everything the OS offers is declared in `orb.h`,
in the SDK folder. Read it next to `main.c`.

### The caps your app asks for

The template asks for none: `"caps": []`. Add a cap to `app.json` only when you use the
calls behind it. The caps are `power`, `net`, `sd_read`, `themes`, `sound`, `location`,
`ring`, `press` and `photos`. The declaration is the consent, so ask for the fewest you
can. A new cap on a later release always waits for review on the site (see below).

For a real app with a cap, the flight tracker in this repo (`apps/flights`) asks for
`net` and `location`, and the clock (`apps/clock`) asks for `sound`. The template itself
is the smallest app there is. Study it first.

## 3. Build it

```sh
make
```

`make` fetches the SDK named in `sdk.txt` once, then writes `build/<slug>.orbapp`. The
same step by hand:

```sh
python3 orb-sdk-<version>/orbsdk.py build .
python3 orb-sdk-<version>/orbsdk.py pack .
python3 orb-sdk-<version>/orbsdk.py inspect build/<slug>.orbapp
```

`build` compiles to `build/<slug>.wasm`. `pack` builds, then writes the `.orbapp`.
`inspect` reads a container back so you can see its header. The build is deterministic:
unchanged sources give byte-identical output. It refuses any import the OS does not
bind, and it compiles with `-Werror`, so a warning is a failed build.

## 4. Run it on an orb

There are two ways.

**From the command line, over your LAN.** Pair once, then install:

```sh
python3 orb-sdk-<version>/orbsdk.py pair <orb ip or name>
make install ORB=<orb ip or name>
```

`pair` asks you to press the knob on the orb when it prompts you. An orb that requires
pairing refuses `install` until you have done this. `install` uploads the container to
the orb's card and installs it. The orb reboots to load a code app. The same install
can be run directly with `orbsdk.py install . --orb <orb ip or name>`.

**From Orb Manager.** Open **Apps**, choose **Import**, pick `build/<slug>.orbapp` and
install it from there.

An orb accepts only signed apps. Your own build is unsigned, so turn on developer mode on
the orb to install it. Apps that come through the site are signed for you.

When an install is refused, the orb gives a reason, and the table under
[Install](README.md#install) in the reference lists each one. A same-version
rebuild is refused as `same_version`, so bump `version.txt` when you want an orb that
already has the app to take a new build.

## 5. Publish

Publishing has two sides: your account on the site, and your CI.

**Account side.** Sign in at theorb.studio, open `/dev`, accept the developer agreement,
and mint an app token for your app's slug. Your first upload with it claims the slug for
you. (A developer token publishes every app you already own, so it cannot claim a new
one.) The site's `/dev/start` page walks through each of these steps, so this guide does
not repeat them. The token is shown once. Copy it into your repository's secrets as
`ORB_SITE_TOKEN`.

**CI side.** The template's workflow already does this. When you push a tag equal to the
contents of `version.txt`:

```sh
git tag v0.1.0 && git push --tags
```

the workflow builds the app, makes a GitHub release with the `.orbapp`, and, when the
`ORB_SITE_TOKEN` secret is set, publishes to the site. With no secret, the site step is
skipped and you get the GitHub release only. Set the repository variable `ORB_SITE` only if
you publish to a site other than `theorb.studio`.

The publish step is one SDK command, and you can run it yourself with the token in the
environment:

```sh
ORB_SITE_TOKEN=... python3 orb-sdk-<version>/orbsdk.py publish --site theorb.studio build/<slug>.orbapp
```

Add `--dry-run` first to see what would be sent. It needs no token and makes no request.
On success it prints one line: `publish: <slug> <version> -> pending`, `live`, `skipped`
or `already published`. A refusal prints the site's reason and the command exits non-zero.

### Review

- Every check runs on every upload: the version must be higher than the last, and size
  and format limits apply.
- An upload from an untrusted developer waits for a human review before it goes live.
  `pending` means it is in the queue.
- A trusted developer's upload goes live after the checks pass, with one exception: a
  version that asks for any cap the last live version did not have always waits for
  review, trusted or not.
- The same version with different bytes is refused. Bump `version.txt` and tag again.

## Where to go next

- [SDK-REFERENCE.md](SDK-REFERENCE.md): every call the OS offers, grouped by area, what each
  cap unlocks, the limits, and what an app cannot do.
- [README.md](README.md): the manifest in full, settings, the knob, the ABI and the
  rules the OS enforces (time budget, memory).
- `orb.h` and `orb_dial.h` in the SDK folder: every call the OS offers.
- `binds.json`: every import the OS binds, with its signature.

# The baker: the one environment gorb-os shelf-theme bakes are made in, so a bake on a
# laptop, on DOCKER-BOY and in CI are the same bytes (the owner's ruling: bakes happen in
# DOCKER-BOY's env, so that env lives here, in the repo). Bakes run in this image with
# `make rebake-shelf`; the check that the shelf still matches it is `make rebake-shelf-check`.
#
# Pinned three ways deep, in the .delegate/Dockerfile's style: the base image by digest,
# apt at fixed snapshot.debian.org timestamps, and EVERY installed package at an exact
# version (pins.txt). A pin missing from these indexes, or an apt solve that wants a
# version off the list, fails the build loudly — which is the point: this image is only
# worth having if a bump is a deliberate commit. The pin set is the hard-dependency
# closure of chromium + the fonts + python3 + gcc + zlib1g-dev on the canonical bake host,
# at that host's installed versions; anything already in the base (apt, dpkg, tzdata) rides
# the digest instead of a pin. To bump: fix the pins and the timestamp together, rebuild
# (`make bake-image`), re-bake (`make rebake-shelf`), and expect drift to say so.

FROM debian:trixie@sha256:3cda3ca472ce45507a5109c6a3907093e24d9ae67d55954c9a07a45665dafba2

# Frozen indexes (by-hash: the indexes and every .deb are content-addressed on the server).
# main at 20261115T211033Z; security at 20261120T001310Z, the first archive moment whose
# Packages carries chromium 156.0.8078.79 (a DSA point release, live in security only until
# it migrated to main) — and every other pinned version is in one of these two indexes.
# check-valid-until=no: a snapshot's InRelease carries the Valid-Until of its day, so apt
# refuses it once that day has passed; the archive is frozen on purpose, so expiry is moot.
RUN printf '%s\n' \
      'deb [by-hash=force check-valid-until=no] http://snapshot.debian.org/archive/debian/20261115T211033Z trixie main' \
      'deb [by-hash=force check-valid-until=no] http://snapshot.debian.org/archive/debian-security/20261120T001310Z trixie-security main' \
      > /etc/apt/sources.list && \
    rm -f /etc/apt/sources.list.d/* && \
    apt-get -o Acquire::Retries=5 update

# Chromium for the bakes (orbchrome.py picks ORB_CHROME, below); fontconfig plus exactly the
# fonts the fallback stacks resolve to (fc-match: DejaVu for sans, Liberation for Arial,
# Noto Color Emoji) — a different font is a different bake; python3 for the tooling; and gcc
# with zlib1g-dev because rebake_shelf.py --check's label battery (BF11) builds the C reader.
# Nothing else: no recommend tree, no editors, no network tools beyond apt's own.
COPY pins.txt /tmp/bake-pins.txt
RUN apt-get -o Acquire::Retries=5 -o APT::Immediate-Configure=0 install -y --allow-downgrades --no-install-recommends \
        $(tr '\n' ' ' < /tmp/bake-pins.txt) && \
    rm -rf /var/lib/apt/lists/* /tmp/bake-pins.txt

# The bake runs as this user's uid only through the -u mapping `make rebake-shelf` passes
# (the mount must be written as the checkout's owner); USER bake keeps the image's own
# default non-root. HOME points at a dir that exists under any -u.
RUN useradd --create-home --uid 10001 bake
USER bake
ENV ORB_CHROME=/usr/bin/chromium \
    HOME=/tmp

WORKDIR /work

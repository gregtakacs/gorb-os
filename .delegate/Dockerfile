# The delegate worker's image for this repo: the base worker (node, python, git, chromium,
# opencode) plus exactly what this repo's CI installs, at CI's versions (.github/workflows/ci.yml):
# clang 21 for the byte-exact app shelf, ESP-IDF v5.5.6 for the firmware, Go from
# tools/orb-manager/go.mod for the hub, Pillow/NumPy/tzdata for the host suites. What CI runs,
# a worker can run; what only a person or the host has (an orb, a Mac, Windows Chrome, signing
# keys) stays with the orchestrator.
#
# Built on the host, never by a worker: `delegate build --repo .` (delegate 0.8.6+). A change
# here makes the image stale and delegate refuses it until it is rebuilt.
ARG BASE=delegate-worker:local
FROM ${BASE}

# Host suites and the app shelf: clang 21 (the shelf is byte-for-byte), lld, zlib, Pillow, NumPy.
# Every install is pinned exactly (delegate 0.9.7's pin lint, 2026-11-20): the versions are the
# ones this image was last built with on Debian 13. clang/lld are 21.1.8, the same build gorb-os
# pins. A pin that the archive has since dropped fails the build loudly — that is the point: bump
# it on purpose, re-run the shelf check, never let a rebuild pick a compiler up by accident.
ARG LLVM_DEB=1:21.1.8~++20251221032947+2078da43e25a-1~exp1~20251221153113.67
ARG LLVM_KEY_SHA256=8b2a587ffd672c4687e7581dad4b2f6c1bb2ad6b480cd9771ba2ff48e0b8c75d
RUN apt-get update && apt-get install -y --no-install-recommends \
      gnupg=2.4.7-21+deb13u1 zlib1g-dev=1:1.3.dfsg+really1.3.1-1+deb13u1 \
      python3-pil=11.1.0-5+deb13u4 python3-numpy=1:2.2.4+ds-1 tzdata=2026f-0+deb13u1 \
 && curl -fsSL https://apt.llvm.org/llvm-snapshot.gpg.key -o /tmp/llvm.key \
 && echo "${LLVM_KEY_SHA256}  /tmp/llvm.key" | sha256sum -c - \
 && gpg --dearmor -o /usr/share/keyrings/llvm.gpg /tmp/llvm.key && rm /tmp/llvm.key \
 && echo "deb [signed-by=/usr/share/keyrings/llvm.gpg] http://apt.llvm.org/bookworm/ llvm-toolchain-bookworm-21 main" \
      > /etc/apt/sources.list.d/llvm-21.list \
 && apt-get update && apt-get install -y --no-install-recommends clang-21=${LLVM_DEB} lld-21=${LLVM_DEB} \
 && rm -rf /var/lib/apt/lists/*
ENV ORB_CLANG=/usr/lib/llvm-21/bin/clang

# Orb Manager: Go, the version tools/orb-manager/go.mod names (CI reads the same file).
ARG GO_VERSION=1.27.2
RUN curl -fsSL "https://go.dev/dl/go${GO_VERSION}.linux-amd64.tar.gz" | tar -C /usr/local -xz
ENV PATH=/usr/local/go/bin:/usr/lib/llvm-21/bin:${PATH} \
    GOFLAGS="-buildvcs=false -modcacherw"

# Firmware: ESP-IDF v5.5.6 for the esp32s3 (CI's container is espressif/idf:v5.5.6).
RUN apt-get update && apt-get install -y --no-install-recommends \
      flex=2.6.4-8.2+b4 bison=2:3.8.2+dfsg-1+b2 gperf=3.2.1-1 cmake=3.31.6-2 ninja-build=1.12.1-1 \
      ccache=4.11.2-2 libffi-dev=3.4.8-2 libssl-dev=3.5.7-1~deb13u3 dfu-util=0.11-3 \
      libusb-1.0-0=2:1.0.28-1 wget=1.25.0-2 \
 && rm -rf /var/lib/apt/lists/* \
 && git clone --depth 1 --branch v5.5.6 --recursive --shallow-submodules \
      https://github.com/espressif/esp-idf.git /opt/esp/esp-idf \
 && IDF_TOOLS_PATH=/opt/esp/tools /opt/esp/esp-idf/install.sh esp32s3 \
 && chmod -R a+rX /opt/esp \
 && mkdir -p /opt/esp/tools/root_managed_components \
 && chmod 1777 /opt/esp/tools/root_managed_components
# IDF 5.5's component manager writes root_managed_components under IDF_TOOLS_PATH on every
# configure; the worker runs as a normal user (CI runs as root), so it must be writable.
ENV IDF_PATH=/opt/esp/esp-idf IDF_TOOLS_PATH=/opt/esp/tools
RUN python3 -m pip install --break-system-packages --no-cache-dir tzdata==2026.5 esp-idf-nvs-partition-gen==0.1.9

# Fail the build, not the first task: every tool a verify names answers, through a LOGIN shell
# (bash -lc, as every verify runs), so a PATH that a login shell loses is caught here.
RUN DELEGATE_PATH="$PATH" bash -lc 'go version && clang --version | head -1 && "$ORB_CLANG" --version | head -1 \
      && python3 -c "import PIL, numpy" && . "$IDF_PATH/export.sh" >/dev/null && idf.py --version'


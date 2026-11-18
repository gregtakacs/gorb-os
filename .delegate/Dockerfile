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
RUN apt-get update && apt-get install -y --no-install-recommends \
      gnupg zlib1g-dev python3-pil python3-numpy tzdata \
 && curl -fsSL https://apt.llvm.org/llvm-snapshot.gpg.key | gpg --dearmor -o /usr/share/keyrings/llvm.gpg \
 && echo "deb [signed-by=/usr/share/keyrings/llvm.gpg] http://apt.llvm.org/bookworm/ llvm-toolchain-bookworm-21 main" \
      > /etc/apt/sources.list.d/llvm-21.list \
 && apt-get update && apt-get install -y --no-install-recommends clang-21 lld-21 \
 && rm -rf /var/lib/apt/lists/*
ENV ORB_CLANG=/usr/lib/llvm-21/bin/clang

# Orb Manager: Go, the version tools/orb-manager/go.mod names (CI reads the same file).
ARG GO_VERSION=1.27.2
RUN curl -fsSL "https://go.dev/dl/go${GO_VERSION}.linux-amd64.tar.gz" | tar -C /usr/local -xz
ENV PATH=/usr/local/go/bin:/usr/lib/llvm-21/bin:${PATH} \
    GOFLAGS="-buildvcs=false -modcacherw"

# Firmware: ESP-IDF v5.5.6 for the esp32s3 (CI's container is espressif/idf:v5.5.6).
RUN apt-get update && apt-get install -y --no-install-recommends \
      flex bison gperf cmake ninja-build ccache libffi-dev libssl-dev dfu-util libusb-1.0-0 wget \
 && rm -rf /var/lib/apt/lists/* \
 && git clone --depth 1 --branch v5.5.6 --recursive --shallow-submodules \
      https://github.com/espressif/esp-idf.git /opt/esp/esp-idf \
 && IDF_TOOLS_PATH=/opt/esp/tools /opt/esp/esp-idf/install.sh esp32s3 \
 && chmod -R a+rX /opt/esp
ENV IDF_PATH=/opt/esp/esp-idf IDF_TOOLS_PATH=/opt/esp/tools
RUN python3 -m pip install --break-system-packages --no-cache-dir tzdata==2026.5 esp-idf-nvs-partition-gen==0.1.9

# Fail the build, not the first task: every tool a verify names answers, through a LOGIN shell
# (bash -lc, as every verify runs), so a PATH that a login shell loses is caught here.
RUN DELEGATE_PATH="$PATH" bash -lc 'go version && clang --version | head -1 && "$ORB_CLANG" --version | head -1 \
      && python3 -c "import PIL, numpy" && . "$IDF_PATH/export.sh" >/dev/null && idf.py --version'


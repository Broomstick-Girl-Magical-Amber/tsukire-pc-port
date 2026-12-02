# The container where tools/dev/android_kit/build_kit.sh builds the recompilation kit of the Android app.
# Started by tools/dev/build_android_kit.ps1 (Windows, Docker Desktop) or tools/dev/build_android_kit.sh (Linux);
# the image is built once (~6 GB: Android SDK command-line tools, two NDKs, the .NET SDK) and reused.
#   NDK_VERSION   the NDK of the Android pack (its pack.json "ndk"): clang, lld, libcapstone and the harness
#   NDK_PYTHON    the NDK CPython's Android/android-env.sh is tested with (CPython 3.13.18: 27.3.13750724)
FROM ubuntu:24.04

ARG CMDLINE_TOOLS=13114758
ARG NDK_VERSION=30.0.16248370
ARG NDK_PYTHON=27.3.13750724
ARG DOTNET_CHANNEL=10.0

ENV DEBIAN_FRONTEND=noninteractive \
    ANDROID_HOME=/opt/android-sdk \
    ANDROID_NDK_VERSION=${NDK_VERSION} \
    DOTNET_ROOT=/opt/dotnet \
    DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    DOTNET_NOLOGO=1

# build tools; the -dev libraries are for the build machine's Python (CPython's Android build makes one first);
# a JRE for the SDK's sdkmanager; libicu for the .NET SDK
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl unzip zip xz-utils git patch file make cmake ninja-build build-essential pkg-config \
        python3 openjdk-17-jre-headless libicu-dev \
        zlib1g-dev libffi-dev libssl-dev libbz2-dev liblzma-dev libsqlite3-dev libreadline-dev libncurses-dev uuid-dev \
    && rm -rf /var/lib/apt/lists/*

# Android SDK command-line tools and the two NDKs
RUN mkdir -p "$ANDROID_HOME/cmdline-tools" \
    && curl -fL --retry 5 -o /tmp/cmdline-tools.zip \
        "https://dl.google.com/android/repository/commandlinetools-linux-${CMDLINE_TOOLS}_latest.zip" \
    && unzip -q /tmp/cmdline-tools.zip -d "$ANDROID_HOME/cmdline-tools" \
    && mv "$ANDROID_HOME/cmdline-tools/cmdline-tools" "$ANDROID_HOME/cmdline-tools/latest" \
    && rm /tmp/cmdline-tools.zip \
    && (yes | "$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" --licenses > /dev/null) \
    && "$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" --install "ndk;${NDK_VERSION}" "ndk;${NDK_PYTHON}" > /dev/null \
    && test -x "$ANDROID_HOME/ndk/${NDK_VERSION}/toolchains/llvm/prebuilt/linux-x86_64/bin/clang" \
    && test -x "$ANDROID_HOME/ndk/${NDK_PYTHON}/toolchains/llvm/prebuilt/linux-x86_64/bin/clang"

# .NET SDK (the harness: NativeAOT for linux-bionic-arm64, and a host build to check it)
RUN curl -fL --retry 5 -o /tmp/dotnet-install.sh https://dot.net/v1/dotnet-install.sh \
    && bash /tmp/dotnet-install.sh --channel "${DOTNET_CHANNEL}" --install-dir /opt/dotnet \
    && rm /tmp/dotnet-install.sh \
    && /opt/dotnet/dotnet --version

ENV PATH=/opt/dotnet:$PATH
WORKDIR /work

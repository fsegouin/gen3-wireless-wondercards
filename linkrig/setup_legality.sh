#!/bin/sh
# Set up the optional PKHeX legality check (legality.sh), apart from the rest
# of the rig: nothing else needs it.
#
# usage: ./setup_legality.sh
#
# Puts in third_party/, and nowhere else:
#   dotnet/       the .NET SDK, from Microsoft's archive, checked against the
#                 SHA-512 Microsoft publishes for it, pinned below
#   dotnet-home/  what .NET and NuGet would otherwise keep in the home folder
#   PKHeX/        PKHeX (GPL-3.0) at a fixed commit, for its PKHeX.Core library
#   legality/     the build of legality/, the console program that uses it
# Running it again reuses what is already there.
set -e

DOTNET_SDK=10.0.405
PKHEX_REPO=https://github.com/kwsch/PKHeX.git
PKHEX_COMMIT=95a9d43196354e62679eab04b0ae37ea67dfb9be

if [ $# -ne 0 ]; then
    sed -n '5,13p' "$0" >&2
    exit 2
fi
cd "$(dirname "$0")"
tp=$(pwd)/third_party
mkdir -p "$tp"

# The SDK archive for this machine. Its hash is Microsoft's published SHA-512,
# pinned here so the download is checked against a value not served by the
# same host.
case "$(uname -s)-$(uname -m)" in
    Darwin-arm64)
        rid=osx-arm64
        sha512=4930fde3d05c805ea811953d18fdad639dc5b06d865a24a5cbfa19552ec136b5cd30795d73c9cac5df4ec7e3f8c9236df154d2edb3ee3adbee0156f674cf4543 ;;
    Darwin-x86_64)
        rid=osx-x64
        sha512=7bfabbb3225bf94932bbc22e2bd736b4198c4411845de25e0f20c890acc018d3748932e243110a378d328e4fef46869e484d74078b180fbf596f5ded22db77e5 ;;
    Linux-aarch64)
        rid=linux-arm64
        sha512=edd11c67120c01ca567547f5eaf018fbff6dad7f3bf09b2528b81f4e52c99aec931be3a486552578b988937ef3fabf7a097e9d9fdc91473c79503ae3cee8d7bb ;;
    Linux-x86_64)
        rid=linux-x64
        sha512=04194d97c08e371b9a91fa0617ad23dc6b228d3f7c776201c01af1433d569f95f3f30c88c6617c3bbc70f54eb8b4c4333a8b02bdb3ec80fb684dce54e2a37da5 ;;
    *) echo "no .NET SDK build for $(uname -s) $(uname -m)" >&2; exit 1 ;;
esac
url=https://builds.dotnet.microsoft.com/dotnet/Sdk/$DOTNET_SDK/dotnet-sdk-$DOTNET_SDK-$rid.tar.gz

if [ "$("$tp/dotnet/dotnet" --version 2>/dev/null)" != "$DOTNET_SDK" ]; then
    download=$(mktemp -d "$tp/download.XXXXXX")
    trap 'rm -rf "$download"' EXIT
    echo "downloading $url"
    curl -fsSL "$url" -o "$download/sdk.tar.gz"
    echo "$sha512  $download/sdk.tar.gz" | shasum -a 512 -c -
    rm -rf "$tp/dotnet"
    mkdir -p "$tp/dotnet"
    tar -xzf "$download/sdk.tar.gz" -C "$tp/dotnet"
    rm -rf "$download"
    trap - EXIT
fi

if [ ! -d "$tp/PKHeX/.git" ]; then
    git init --quiet "$tp/PKHeX"
    git -C "$tp/PKHeX" remote add origin "$PKHEX_REPO"
fi
if [ "$(git -C "$tp/PKHeX" rev-parse --verify --quiet HEAD)" != "$PKHEX_COMMIT" ]; then
    git -C "$tp/PKHeX" fetch --quiet --depth 1 origin "$PKHEX_COMMIT"
    git -C "$tp/PKHeX" checkout --quiet --detach "$PKHEX_COMMIT"
fi

# Keep .NET's and NuGet's files in third_party/, send no telemetry, and leave
# no build servers running.
export HOME="$tp/dotnet-home"
export DOTNET_CLI_HOME="$tp/dotnet-home"
export NUGET_PACKAGES="$tp/dotnet-home/packages"
export DOTNET_ROOT="$tp/dotnet"
export DOTNET_CLI_TELEMETRY_OPTOUT=1
export DOTNET_NOLOGO=1
export DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1
export DOTNET_GENERATE_ASPNET_CERTIFICATE=false
export DOTNET_ADD_GLOBAL_TOOLS_TO_PATH=false
export DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE=1
export DOTNET_CLI_USE_MSBUILD_SERVER=0
mkdir -p "$HOME"
"$tp/dotnet/dotnet" build legality/Legality.csproj --configuration Release --nologo \
    -nodeReuse:false -p:UseSharedCompilation=false
echo "PKHeX legality check ready: ./legality.sh"

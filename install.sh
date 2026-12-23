#!/bin/sh
# Installs secret-manager from its GitHub releases.
#
#   curl -fsSL https://github.com/lukeshay/secret-manager/releases/latest/download/install.sh | sh
#
# Options (pass after `sh -s --`), or the variable in brackets:
#   --version X.Y.Z   version to install, default latest   [SECRET_MANAGER_VERSION]
#   --dir PATH        where to put it, default ~/.local/bin [SECRET_MANAGER_DIR]
#
# While the repo is private, set GITHUB_TOKEN (or GH_TOKEN) to a token that can read it.
set -eu

REPO=lukeshay/secret-manager

die() { echo "install: $*" >&2; exit 1; }

# api PATH_OR_URL ACCEPT: the token goes through stdin, so it never shows in the process list.
api() {
    case $1 in https://*) url=$1 ;; *) url=${SECRET_MANAGER_API:-https://api.github.com}/repos/$REPO/$1 ;; esac
    printf 'header = "Authorization: Bearer %s"\n' "$token" | curl -fsSL --retry 3 -K - -H "Accept: $2" "$url"
}

# fetch NAME: a release file, publicly if possible and with the token if not.
fetch() {
    if curl -fsSL --retry 3 -o "$tmp/$1" "$base/$1" 2>/dev/null; then return; fi
    [ -n "$token" ] || die "could not download $1 for ${version:-the latest release}. If the repo is private, set GITHUB_TOKEN"
    if [ ! -f "$tmp/release.json" ]; then
        api "releases/$ref" application/vnd.github+json > "$tmp/release.json" || die "could not read the ${version:-latest} release with GITHUB_TOKEN"
    fi
    # Each asset's API url comes before its name.
    # shellcheck disable=SC2020
    asset=$(tr ',{}' '\n\n\n' < "$tmp/release.json" | awk -F'"' -v want="$1" '
        $2 == "url" && $4 ~ /\/releases\/assets\// { url = $4 }
        url != "" && $2 == "name" && $4 == want { print url; exit }')
    [ -n "$asset" ] || die "the release has no $1"
    api "$asset" application/octet-stream > "$tmp/$1" || die "could not download $1"
}

main() {
    version=${SECRET_MANAGER_VERSION:-}
    dir=${SECRET_MANAGER_DIR:-${HOME:-}/.local/bin}
    token=${GITHUB_TOKEN:-${GH_TOKEN:-}}
    while [ $# -gt 0 ]; do
        [ $# -ge 2 ] || die "$1 needs a value"
        case $1 in
            --version) version=$2 ;;
            --dir) dir=$2 ;;
            *) die "unknown option $1" ;;
        esac
        shift 2
    done
    version=${version#v}
    case $version in *[!0-9.]*) die "bad version $version" ;; esac

    command -v curl >/dev/null || die "curl is required"
    case $(uname -s) in Linux) os=linux ;; Darwin) os=macos ;; *) die "unsupported system $(uname -s)" ;; esac
    case $(uname -m) in x86_64 | amd64) arch=x64 ;; aarch64 | arm64) arch=arm64 ;; *) die "unsupported CPU $(uname -m)" ;; esac
    # Under Rosetta, uname says x86_64 on Apple silicon.
    if [ $os = macos ] && [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = 1 ]; then arch=arm64; fi
    [ $os-$arch != macos-x64 ] || die "Intel Macs are not supported"

    host=${SECRET_MANAGER_HOST:-https://github.com}
    if [ -n "$version" ]; then
        base=$host/$REPO/releases/download/v$version ref=tags/v$version
    else
        base=$host/$REPO/releases/latest/download ref=latest
    fi

    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    trap 'exit 1' HUP INT TERM
    archive=secret-manager-$os-$arch.tar.gz
    fetch checksums.txt
    fetch "$archive"
    want=$(awk -v f="$archive" '$2 == f { print $1 }' "$tmp/checksums.txt")
    if command -v sha256sum >/dev/null; then got=$(sha256sum < "$tmp/$archive"); else got=$(shasum -a 256 < "$tmp/$archive"); fi
    [ -n "$want" ] && [ "${got%% *}" = "$want" ] || die "checksum mismatch for $archive"

    tar -xzf "$tmp/$archive" -C "$tmp" secret-manager
    mkdir -p "$dir"
    # Into place in one step, so a running copy is never half-written.
    cp "$tmp/secret-manager" "$dir/.secret-manager.$$"
    chmod 755 "$dir/.secret-manager.$$"
    mv -f "$dir/.secret-manager.$$" "$dir/secret-manager"
    echo "Installed $("$dir/secret-manager" --version) to $dir/secret-manager"
    case ":$PATH:" in *":$dir:"*) ;; *) echo "Add $dir to your PATH to use it." ;; esac
}

main "$@"

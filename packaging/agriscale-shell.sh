#!/bin/sh
# Opens a shell in which `agriscale` is a command.
#
# Run it, or double-click it on macOS where it is named
# `agriscale-shell.command`. Nothing is installed and nothing outside
# this shell is changed: the PATH is set for this shell only.
#
# The folder is found from the script's own location, so moving or
# renaming it breaks nothing.
set -e
dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PATH="$dir:$PATH"
export PATH
cd "$HOME"
printf '\n  agriscale is ready in this shell.\n\n'
printf '  Try:  agriscale selftest\n        agriscale --help\n\n'
exec "${SHELL:-/bin/sh}"

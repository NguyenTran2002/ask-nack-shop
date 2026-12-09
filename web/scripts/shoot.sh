#!/bin/zsh
# Screenshots in headless Chrome, for comparing the app with the approved mockup.
#
#   web/scripts/shoot.sh app <scene> [extra-query]          # needs `npm run dev` running in web/
#   MOCKUP=/path/to/flow-look-a-v2.html web/scripts/shoot.sh mockup <state> [extra-query]
#
# app:    http://localhost:5173/?scene=<scene>&still=1<extra>   at ${SIZE:-1440,856}
# mockup: file://$MOCKUP?theme=light&state=<state>&still=1<extra>   at 1440,900 (its 44 px bar included)
# Output: web/.shots/<app|mockup>-<scene>.png (git-ignored); TAG=dark makes it <app|mockup>-<scene>-dark.png.
# Scenes: start working answer partners cart receipt error many extended unverified tools tools-figures tools-colors
# tools-cart tools-partners (the last five: a turn caught mid-work). `extra-query` starts with &,
# for example "&steps=open" or "&theme=dark". CHROME overrides the browser path. Prints the file path.
set -u
cd "${0:A:h}/.." || exit 1
CHROME="${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
mode="${1:-}"; name="${2:-}"; extra="${3:-}"
if [[ -z $name || ( $mode != app && $mode != mockup ) ]]; then
  print -u2 "usage: shoot.sh app <scene> [extra-query] | MOCKUP=<flow-look-a-v2.html> shoot.sh mockup <state> [extra-query]"
  exit 2
fi
if [[ $mode == app ]]; then
  # An unknown scene name falls back to the Start screen, so refuse it instead of photographing that.
  if [[ ! " start working answer partners cart receipt error many extended unverified tools tools-figures tools-colors tools-cart tools-partners " == *" $name "* ]]; then
    print -u2 "shoot.sh: unknown scene '$name'. Scenes: start working answer partners cart receipt error many extended unverified tools tools-figures tools-colors tools-cart tools-partners"
    exit 2
  fi
  size="${SIZE:-1440,856}"
  url="http://localhost:5173/?scene=${name}&still=1${extra}"
  if ! curl -sf -o /dev/null --max-time 3 "http://localhost:5173/"; then
    print -u2 "shoot.sh: nothing answers on http://localhost:5173/. Start it first: (cd web && npm run dev &)"
    exit 1
  fi
else
  size="1440,900"
  if [[ -z ${MOCKUP:-} || ! -f $MOCKUP ]]; then
    print -u2 "shoot.sh: set MOCKUP to the path of flow-look-a-v2.html"
    exit 1
  fi
  url="file://${MOCKUP}?theme=light&state=${name}&still=1${extra}"
fi
mkdir -p .shots
out="${PWD}/.shots/${mode}-${name}${TAG:+-$TAG}.png"
rm -f "$out"
# A fresh profile each run, so no cached state leaks between shots.
profile="$(mktemp -d)"
"$CHROME" --headless=new --hide-scrollbars --disable-gpu --no-first-run --user-data-dir="$profile" \
  --window-size="$size" --virtual-time-budget=4000 --screenshot="$out" "$url" >/dev/null 2>&1
rm -rf "$profile"
if [[ ! -s $out ]]; then
  print -u2 "shoot.sh: Chrome wrote no screenshot for $url"
  exit 1
fi
print "$out"

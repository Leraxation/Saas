#!/usr/bin/env bash
#
# Cut the unveiling's four clips into the frame sequence the page scrubs.
#
#   ./scripts/cut-unveil-film.sh pull.mp4 orbit.mp4 explode.mp4 assemble.mp4
#
# Each argument may carry a trim and a frame count, and a leading ~ to run the
# clip backwards: [~]file[@start-end][:frames]
#   ./scripts/cut-unveil-film.sh pull.mp4@0.4-7.6:110 … ~explode2.mp4@0-4:72
#
# Consecutive clips share a keyframe, so the first frame of clips 2-4 is
# dropped. Output: public/unveil/film/{2k,1k}/f000.webp …, and the segment
# table on stdout, to paste into lib/unveil/film-source.ts.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="${OUT:-$ROOT/public/unveil/film}"
Q_HI="${Q_HI:-68}"
Q_LO="${Q_LO:-66}"
[ $# -eq 4 ] || { sed -n '3,15p' "$0"; exit 1; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
rm -rf "$OUT/2k" "$OUT/1k"
mkdir -p "$OUT/2k" "$OUT/1k"

n=0
names=(pull orbit explode assemble)
for k in 0 1 2 3; do
  arg="${@:k+1:1}"
  frames=96
  [[ "$arg" =~ :([0-9]+)$ ]] && { frames="${BASH_REMATCH[1]}"; arg="${arg%:*}"; }
  reverse=""
  [[ "$arg" == "~"* ]] && { reverse=",reverse"; arg="${arg:1}"; }
  file="$arg"; from=0
  to=""
  [[ "$arg" =~ ^(.*)@([0-9.]+)-([0-9.]+)$ ]] && { file="${BASH_REMATCH[1]}"; from="${BASH_REMATCH[2]}"; to="${BASH_REMATCH[3]}"; }
  [ -n "$to" ] || to=$(ffprobe -v error -select_streams v -show_entries stream=duration -of csv=p=0 "$file")
  fps=$(awk "BEGIN{print ($frames-1)/($to-$from-0.05)}")
  mkdir -p "$TMP/$k"
  ffmpeg -hide_banner -loglevel error -y -ss "$from" -to "$to" -i "$file" -an \
    -vf "fps=$fps:round=near,trim=end_frame=$frames$reverse" "$TMP/$k/%04d.png"
  start=$n
  first=1
  for f in "$TMP/$k"/*.png; do
    if [ "$first" = 1 ] && [ "$k" -gt 0 ]; then first=0; continue; fi
    first=0
    mv "$f" "$TMP/$(printf 'f%03d' "$n").png"
    n=$((n + 1))
  done
  [ "$k" -gt 0 ] && start=$((start - 1))
  echo "  { id: \"${names[k]}\", from: $start, to: $((n - 1)) },"
done

encode() {
  b="$(basename "$1" .png)"
  ffmpeg -hide_banner -loglevel error -y -i "$1" -vf "scale=2560:-2:flags=lanczos" -c:v libwebp -quality "$3" -compression_level 4 "$2/2k/$b.webp"
  ffmpeg -hide_banner -loglevel error -y -i "$1" -vf "scale=1280:-2:flags=lanczos" -c:v libwebp -quality "$4" -compression_level 4 "$2/1k/$b.webp"
}
export -f encode
ls "$TMP"/f*.png | xargs -P "$(nproc)" -I{} bash -c 'encode "$@"' _ {} "$OUT" "$Q_HI" "$Q_LO"
echo "count: $n · 2k $(du -sh "$OUT/2k" | cut -f1) · 1k $(du -sh "$OUT/1k" | cut -f1)"

#!/bin/sh
# scp palsu untuk e2e: salin dari /remote{path-remote} ke tujuan lokal.
for a; do src_arg="$prev"; prev="$a"; done
src="${src_arg#*:}"; dst="$a"
[ -f "/remote$src" ] || { echo "scp: $src: No such file or directory" >&2; exit 1; }
cp "/remote$src" "$dst"

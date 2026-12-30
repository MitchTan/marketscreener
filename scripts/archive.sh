#!/usr/bin/env bash
# Add the new review files to the archive branch, encrypted. Files there are only ever added, and the push is never forced.
set -euo pipefail

out=$(mktemp -d)
python -m pipeline.vault archive "$out"

export GIT_AUTHOR_NAME="github-actions[bot]" GIT_AUTHOR_EMAIL="41898282+github-actions[bot]@users.noreply.github.com"
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
export GIT_INDEX_FILE="$out/.index"
add() { git update-index --add --cacheinfo "100644,$1,$2"; }

parent=()
found=0
git ls-remote --exit-code origin refs/heads/archive > /dev/null || found=$?
if [ "$found" = 0 ]; then
  if [ -z "$(ls "$out")" ]; then echo "Archive: nothing new"; exit 0; fi
  git fetch --quiet --depth 1 origin archive
  parent=(-p "$(git rev-parse FETCH_HEAD)")
  git read-tree FETCH_HEAD
elif [ "$found" = 2 ]; then  # the branch does not exist yet
  git read-tree --empty
  # The stored history just after the first reviews, made before there was an archive. They hold the headlines of those runs.
  while read -r commit name; do
    if git fetch --quiet --depth 1 origin "$commit"; then
      add "$(git rev-parse "$commit:store.enc")" "before-the-archive/$name.enc"
    else
      echo "::warning::The stored history $name could not be recovered"
    fi
  done <<'LIST'
fdaafc742330e8676a4a3a3e3985342a1e54af5f 2026-12-29-global-macro
39465e1719d674f2fb62c83bc4daf7bec017bd7a 2026-12-30-global-macro
3bf55c9fc87e7d37fc25b27ce4e82e2dfb9a9b89 2026-12-30-other-styles
LIST
else
  echo "::warning::The archive branch could not be read"; exit 1
fi

shopt -s nullglob
for file in "$out"/*.enc; do
  name=$(basename "$file")
  path="${name:0:4}/$name"
  if [ -n "$(git ls-files -- "$path")" ]; then echo "::warning::$path is already in the archive and stays as it is"; continue; fi
  add "$(git hash-object -w "$file")" "$path"
done
commit=$(git commit-tree "$(git write-tree)" ${parent[@]+"${parent[@]}"} -m "Add reviews")
git push --quiet origin "$commit:refs/heads/archive"
rm -f data/archive/*.json
echo "Archive: $(git ls-files | wc -l) files in all"

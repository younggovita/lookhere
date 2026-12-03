#!/bin/bash
# Used by .github/workflows/mac-build.yml: exits 0 only if release v<version> is still a draft and
# already holds the Windows installer, so the Mac build never creates a release (wrong notes) or
# touches one that is live.
set -euo pipefail
V="$1"
REPO="$(python3 -c "import json; print(json.load(open('release.json'))['repo'])")"
STATE="$(gh api "repos/$REPO/releases" --paginate --jq ".[] | select(.tag_name == \"v$V\") | {draft, assets: [.assets[].name]}")"
if [ -z "$STATE" ]; then echo "::error::No release v$V yet: publish the Windows installer first"; exit 1; fi
echo "$STATE"
if [ "$(echo "$STATE" | head -1 | python3 -c 'import json,sys; print(json.loads(sys.stdin.readline())["draft"])')" != "True" ]; then
  echo "::error::Release v$V is already live; it can't be changed"; exit 1
fi
if ! echo "$STATE" | head -1 | python3 -c "import json,sys; a=json.loads(sys.stdin.readline())['assets']; sys.exit(0 if 'Lookhere-Setup-$V.exe' in a else 1)"; then
  echo "::error::Draft v$V has no Lookhere-Setup-$V.exe yet"; exit 1
fi
echo "Draft v$V is ready for the Mac installer"

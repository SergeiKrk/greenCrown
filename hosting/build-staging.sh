#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
yarn build

# The form endpoint runs separately on ann2. Never publish PHP or its private
# configuration as static files.
rm -rf dist/private dist/libs
find dist -regextype posix-extended -type f \
  \( -iregex '.*\.(php[0-9]*|phps|phtml|phar|pht)([.~].*)?' -o -name '.htaccess' \) -delete

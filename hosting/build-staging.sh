#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
yarn build

# The form endpoint runs separately on ann2. Never publish PHP or its private
# configuration as static files.
rm -rf dist/private dist/libs
find dist -type f \( -iname '*.php' -o -name '.htaccess' \) -delete

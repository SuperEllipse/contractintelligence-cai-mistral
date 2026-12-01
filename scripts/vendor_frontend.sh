#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
vendor="$root/app/frontend/vendor"
mkdir -p "$vendor"

download() {
  local package="$1"
  local version="$2"
  local path="$3"
  local output="$4"
  curl --fail --location --silent --show-error \
    "https://cdn.jsdelivr.net/npm/${package}@${version}/${path}" \
    --output "$vendor/$output"
}

download react 18.3.1 umd/react.production.min.js react.production.min.js
download react-dom 18.3.1 umd/react-dom.production.min.js react-dom.production.min.js
download @babel/standalone 7.28.5 babel.min.js babel.min.js
download marked 16.4.2 lib/marked.umd.js marked.umd.js

{
  printf '%s\n' \
    "react 18.3.1" \
    "react-dom 18.3.1" \
    "@babel/standalone 7.28.5" \
    "marked 16.4.2" \
    "" \
    "SHA-256"
  (cd "$vendor" && sha256sum \
    react.production.min.js \
    react-dom.production.min.js \
    babel.min.js \
    marked.umd.js)
} > "$vendor/VERSIONS.txt"

echo "Vendored frontend libraries in $vendor"
#!/usr/bin/env bash
# Frontend vendoring is implemented in step 5.
set -euo pipefail

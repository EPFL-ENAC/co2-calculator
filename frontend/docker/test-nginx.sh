#!/bin/sh
# Proves the compression negotiation of nginx.conf on the real base image.
# Usage: sh docker/test-nginx.sh dist/spa (after build/precompress.mjs).
# Why: nginx has no brotli module, the .br files are served by plain rules,
# and a wrong Content-Encoding or Content-Type breaks every page.
set -eu
DIST=$(cd "$1" && pwd)
cd "$(dirname "$0")/.."
NAME=co2-perf-brotli
URL=http://127.0.0.1:9466
TMP=$(mktemp -d)
trap 'docker rm -f "$NAME" >/dev/null 2>&1; rm -rf "$TMP"' EXIT
docker rm -f "$NAME" >/dev/null 2>&1 || true
# The map of the chart (#3196): the load balancer sets the header to TRUE
# for a client inside the institution network.
cat > "$TMP/map.conf" <<'MAP'
map $http_x_example_internal $client_outside {
  default 1;
  "" 0;
  "~*^true$" 0;
}
MAP
chmod 644 "$TMP/map.conf"
# A copy of the html root with a stale offnet.html, as an old build leaves
# one: the page must come from the institution folder, never from here.
cp -R "$DIST" "$TMP/html"
echo stale > "$TMP/html/offnet.html"
echo stale > "$TMP/html/offnet.html.br"
chmod -R a+rX "$TMP/html"
docker run -d --name "$NAME" -p 127.0.0.1:9466:8080 --read-only \
  -e APP_ENVIRONMENT=production \
  --tmpfs /tmp:uid=101,gid=101 --tmpfs /var/cache/nginx --tmpfs /var/run \
  -v "$PWD/nginx.conf:/etc/nginx/nginx.conf:ro" \
  -v "$TMP/map.conf:/etc/nginx/client-check/map.conf:ro" \
  -v "$PWD/docker/entrypoint.sh:/docker-entrypoint.d/40-entrypoint.sh:ro" \
  -v "$PWD/institution-default:/usr/local/share/institution/default:ro" \
  -v "$PWD/institution-example:/institution:ro" \
  -v "$TMP/html:/usr/share/nginx/html:ro" \
  nginx/nginx-unprivileged:stable-alpine-slim >/dev/null
i=0
until curl -sf "$URL/ready" >/dev/null; do
  i=$((i + 1)); [ "$i" -lt 40 ] || { docker logs "$NAME"; exit 1; }; sleep 0.25
done

JS=$(grep -o '/assets/[^"]*\.js' "$DIST/index.html" | head -1)
CSS=$(grep -o '/assets/[^"]*\.css' "$DIST/index.html" | head -1)
LONG="public, max-age=31536000, immutable"
SHORT="no-cache, must-revalidate"

# fetch PATH ACCEPT_ENCODING: headers to $TMP/h, body to $TMP/b.
# INTERNAL is the header value of the load balancer; "" sends no header.
INTERNAL=TRUE
fetch() {
  curl -s -o "$TMP/b" -D "$TMP/h" -H "Accept-Encoding: $2" \
    ${INTERNAL:+-H "X-Example-Internal: $INTERNAL"} "$URL$1"
}
header() { grep -i "^$1:" "$TMP/h" | head -1 | cut -d' ' -f2- | tr -d '\r'; }
status() { head -1 "$TMP/h" | cut -d' ' -f2; }
# expect LABEL NAME VALUE: NAME is a header, or "status"; VALUE "" = absent.
expect() {
  got=$(if [ "$2" = status ]; then status; else header "$2"; fi)
  [ "$got" = "$3" ] || { echo "FAIL $1: $2 is '$got', want '$3'"; exit 1; }
  echo "ok   $1: $2 = '$3'"
}
# case LABEL PATH ACCEPT STATUS ENCODING TYPE CACHE VARY
case_() {
  fetch "$2" "$3"
  expect "$1" status "$4"; expect "$1" Content-Encoding "$5"
  expect "$1" Content-Type "$6"; expect "$1" Cache-Control "$7"
  expect "$1" Vary "$8"; expect "$1" X-Content-Type-Options nosniff
}
JST=application/javascript
case_ "js br" "$JS" br 200 br $JST "$LONG" Accept-Encoding
node -e 'const z=require("zlib"),f=require("fs");process.exit(Buffer.compare(z.brotliDecompressSync(f.readFileSync(process.argv[1])),f.readFileSync(process.argv[2])))' "$TMP/b" "$DIST$JS" \
  || { echo "FAIL js br: decoded body differs"; exit 1; }
echo "ok   js br: decoded body equals $JS"
case_ "js br,gzip" "$JS" "br, gzip" 200 br $JST "$LONG" Accept-Encoding
case_ "js gzip" "$JS" gzip 200 gzip $JST "$LONG" Accept-Encoding
case_ "js none" "$JS" "" 200 "" $JST "$LONG" Accept-Encoding
case_ "js identity" "$JS" identity 200 "" $JST "$LONG" Accept-Encoding
case_ "js br;q=0" "$JS" "br;q=0, gzip" 200 gzip $JST "$LONG" Accept-Encoding
case_ "css br" "$CSS" br 200 br text/css "$LONG" Accept-Encoding
case_ "index br" / br 200 br text/html "$SHORT" Accept-Encoding
case_ "route br" /some/route "br, gzip" 200 br text/html "$SHORT" Accept-Encoding
case_ "injectEnv br" /injectEnv.js "br, gzip" 200 gzip $JST "$SHORT" Accept-Encoding
case_ "png br" /institution/favicon-32x32.png br 200 "" image/png "$SHORT" ""
fetch "$JS.br" br; expect "direct .br" status 404
# A versioned font is kept one year, every fixed name revalidated.
FONT=$(curl -s "$URL/theme.css" | sed -n 's|.*url("\(/institution/font-bold\.[0-9]*\.woff2\)").*|\1|p')
[ -n "$FONT" ] || { echo "FAIL versioned font: none in theme.css"; exit 1; }
echo "ok   versioned font: $FONT"
case_ "font versioned" "$FONT" "" 200 "" font/woff2 "$LONG" ""
case_ "font fixed" /institution/font-bold.woff2 "" 200 "" font/woff2 "$SHORT" ""
case_ "logo fixed" /institution/logo.svg "" 200 "" image/svg+xml "$SHORT" ""
# The same content gives the same ETag after a restart, as on another pod.
fetch /institution/logo.svg ""; ETAG=$(header ETag)
docker restart "$NAME" >/dev/null
i=0
until curl -sf "$URL/ready" >/dev/null; do
  i=$((i + 1)); [ "$i" -lt 40 ] || { docker logs "$NAME"; exit 1; }; sleep 0.25
done
fetch /institution/logo.svg ""; expect "logo after restart" ETag "$ETAG"
# A missing file gets index.html with the 404 status: the body is brotli,
# so the header must say so.
fetch /assets/missing-AAAAAAAA.js br
expect "missing br" status 404; expect "missing br" Content-Encoding br
expect "missing br" Vary Accept-Encoding
fetch /assets/missing-AAAAAAAA.js ""
expect "missing none" status 404; expect "missing none" Content-Encoding ""

# Clients outside the institution network (#3196).
fetch / ""; expect "inside" status 200
# The page is the file of the institution folder, here the image default.
PAGE=institution-default/offnet.html
cmp -s "$TMP/b" "$PAGE" && { echo "FAIL inside: got offnet.html"; exit 1; }
# FALSE is the outside value. Any other value that is not TRUE is refused
# too, for example a load balancer that appends to a client header.
for value in FALSE false maybe "TRUE, FALSE"; do
  INTERNAL=$value
  # Every path but the page is closed: the app, its files and the probes.
  for path in / /some/route "$JS" /healthz /ready /health /theme.css \
    /injectEnv.js /favicon.ico /institution/logo.svg /institution/offnet.html; do
    fetch "$path" ""; expect "outside $value $path" status 403
    expect "outside $value $path" Content-Type text/html
    expect "outside $value $path" Cache-Control "$SHORT"
    cmp -s "$TMP/b" "$PAGE" || { echo "FAIL outside $path: not offnet.html"; exit 1; }
  done
  # The /tmp copy has no .br: a stale one in the html root must not show.
  fetch / br; expect "outside br" status 403; expect "outside br" Content-Encoding ""
  fetch /offnet.html ""; expect "outside page" status 200
  cmp -s "$TMP/b" "$PAGE" || { echo "FAIL outside page: not offnet.html"; exit 1; }
  grep -qi "^content-security-policy:.*connect-src 'none'; form-action 'none'" "$TMP/h" \
    || { echo "FAIL outside page: no page policy"; exit 1; }
  echo "ok   outside page: page policy"
  fetch /OFFNET.HTML ""; expect "outside page, capitals" status 403
done
# Two header lines, as a load balancer that adds its own line would send.
got=$(curl -s -o /dev/null -w '%{http_code}' -H "X-Example-Internal: TRUE" \
  -H "X-Example-Internal: TRUE" "$URL/")
[ "$got" = 403 ] || { echo "FAIL two header lines: got '$got', want 403"; exit 1; }
echo "ok   two header lines: $got"
INTERNAL=true
fetch /healthz ""; expect "inside probe, lower case" status 200
# No header: a direct call, as the kubelet does.
INTERNAL=""
for path in /healthz /ready /health /; do
  fetch "$path" ""; expect "direct $path" status 200
done
echo "all checks passed"

#!/bin/sh
# Proves the client check of nginx.conf on the real base image (#3196).
# Usage: sh test-nginx.sh. Why: a client that the load balancer marks as
# outside must never read the docs.
set -eu
cd "$(dirname "$0")"
NAME=co2-docs-nginx
URL=http://127.0.0.1:9467
TMP=$(mktemp -d)
trap 'docker rm -f "$NAME" >/dev/null 2>&1; rm -rf "$TMP"' EXIT
mkdir "$TMP/html" && echo docs > "$TMP/html/index.html"
# The map of the chart: the load balancer sets the header to TRUE for a
# client inside the institution network.
printf '%s\n' 'map $http_x_example_internal $client_outside {' '  default 1;' \
  '  "" 0;' '  "~*^true$" 0;' '}' > "$TMP/map.conf"
chmod -R a+rX "$TMP"
docker rm -f "$NAME" >/dev/null 2>&1 || true
docker run -d --name "$NAME" -p 127.0.0.1:9467:8080 --read-only \
  --tmpfs /tmp --tmpfs /var/cache/nginx --tmpfs /var/run \
  -v "$PWD/nginx.conf:/etc/nginx/conf.d/default.conf:ro" \
  -v "$TMP/map.conf:/etc/nginx/client-check/map.conf:ro" \
  -v "$TMP/html:/usr/share/nginx/html:ro" \
  nginx/nginx-unprivileged:stable-alpine-slim >/dev/null
i=0
until curl -sf "$URL/healthz" >/dev/null; do
  i=$((i + 1)); [ "$i" -lt 40 ] || { docker logs "$NAME"; exit 1; }; sleep 0.25
done
# expect LABEL HEADER_VALUE PATH STATUS LOCATION ("" sends no header)
expect() {
  got=$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' \
    ${2:+-H "X-Example-Internal: $2"} "$URL$3")
  want="$4 $5"
  [ "$got" = "$want" ] || [ "$got" = "$4 http://127.0.0.1:9467$5" ] \
    || { echo "FAIL $1: got '$got', want '$want'"; exit 1; }
  echo "ok   $1: $got"
}
expect "inside" TRUE / 200 ""
expect "inside, lower case" true / 200 ""
expect "outside" FALSE /some/page 302 /
expect "unknown value" maybe / 302 /
expect "appended value" "TRUE, FALSE" / 302 /
expect "probe outside" FALSE /healthz 302 /
expect "probe inside" TRUE /healthz 200 ""
# Two header lines, as a load balancer that adds its own line would send.
got=$(curl -s -o /dev/null -w '%{http_code}' -H "X-Example-Internal: TRUE" \
  -H "X-Example-Internal: TRUE" "$URL/")
[ "$got" = 302 ] || { echo "FAIL two header lines: got '$got', want 302"; exit 1; }
echo "ok   two header lines: $got"
# No header: a direct call, as the kubelet does.
expect "direct probe" "" /healthz 200 ""
expect "direct page" "" / 200 ""
LOCATION=$(curl -s -D - -o /dev/null -H "X-Example-Internal: FALSE" "$URL/" \
  | sed -n 's/^[Ll]ocation: *//p' | tr -d '\r')
[ "$LOCATION" = "/" ] || { echo "FAIL relative redirect: '$LOCATION'"; exit 1; }
echo "ok   relative redirect: $LOCATION"
echo "all checks passed"

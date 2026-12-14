---
status: in-progress
issue: 3196
last_updated: 2026-12-14
summary: Clients outside the EPFL network get an info page, sorted by a header of the load balancer, so the host can move to the public load balancer. The institution folder becomes an image, for the chart and for a Docker Compose file that needs no clone.
---

# 3196: info page for clients outside the EPFL network

## Problem

`co2-calculator.epfl.ch` points to the private load balancer. Off the EPFL
network the browser shows a connection error, and users think the site is
down. DSI agreed (INC0839057) to move the host to the public load balancer
and let us sort the clients ourselves, with no extra audit.

## Decision

One hostname on the public load balancer, and the load balancer says who
is inside. Split DNS is rejected: browsers and operating systems cache DNS
answers across a VPN or Wi-Fi switch, and the page must show on the next
reload.

The OpenShift router cannot do the sorting. Its `ip_allowlist` annotation
reads the TCP peer, which is the load balancer for every request. Since
2026-12-09 the EPFL public load balancer sets `X-EPFL-Internal`: `TRUE` for
a client on the EPFL networks, `FALSE` for the others. For an inside
client, it replaces a header that the client sends (measured on stage,
2026-12-14). The same test from outside is still to do. Each server
behind the router reads that header.

| Path    | Check              | Header present and not `TRUE`       |
| ------- | ------------------ | ----------------------------------- |
| `/`     | frontend nginx     | 403 with `offnet.html`              |
| `/docs` | docs nginx         | 302 to `/`, which shows the page    |
| `/api`  | backend middleware | 403, the backend is never reachable |

A request with no header passes. It did not come through the public load
balancer: it is the kubelet, another pod (taxonomy cache broadcast, #2845)
or the private load balancer. So the check is safe only if the
NetworkPolicies admit the routers alone.

The first version (1.5.5) sorted by client address. Each server took the
right-most `X-Forwarded-For` address outside a list of trusted proxies and
compared it with a list of allowed CIDRs. It worked, but each overlay had
to keep two lists complete, and a load balancer address missing from them
let every client in. The header replaces both lists.

## Shape

- `offnet.html` is an asset of the institution folder, like the logo. It
  is one self-contained file: texts in EN and FR, a language switch, CSS,
  script, logo and icon. An outside client gets this file and no other, so
  the page cannot read `/injectEnv.js`, `/theme.css` or `/institution/`.
  Only a font on an other host can be an external file.
  `frontend/institution-default/offnet.html` is the neutral default, with
  no name, no contact and no VPN link.
- The entrypoint copies the page to `/tmp/institution/`. nginx serves it at
  `/offnet.html`, not through `/institution/`: the sandbox CSP of that
  location stops an inline script.
- nginx (frontend and docs): the file `/etc/nginx/client-check/map.conf`
  sets `$client_outside`. The image ships a file that allows everyone, so
  the check is off unless the chart mounts its own, a `map` on the header.
- Backend: `CLIENT_INTERNAL_HEADER` setting, the name of the header. Empty
  means off.
- A value that is not `TRUE` means outside, in nginx and in the backend.
  That covers `FALSE`, an unknown value and two values, for example a load
  balancer that appends to a client header.
- `/offnet.html` goes out with its own content policy: inline script
  and style, `data:` images and HTTPS fonts, and nothing else. Its script
  cannot call the API, post a form or load a frame. The policy has no
  `sandbox`: that gives the page a null origin, and the EPFL font server
  then refuses the font. What stays possible for a changed institution
  file: its script can read the browser storage of the app and can send
  the browser to an other address.
- Chart: `clientCheck.internalHeader`. One ConfigMap holds `map.conf` for
  both nginx pods, and the backend gets the name as an environment
  variable. An empty value keeps the check off. The chart fails on a value
  that is not a header name, and on the old `clientAllowlist` values: a
  chart that ignored them would turn the check off with no error
  (`make -C helm check-client-check`).

## Institution image

The page is one more file of the institution folder, and more files
follow later, for example the texts. So the folder now travels as an
image, to a cluster and to Docker Compose alike, with no git on the host.

- The institution repository builds an image that holds the folder. The
  image copies the folder into the volume at `/out`, then stops.
- Chart: `frontend.institutionAssets.image` renders an init container
  that runs the image into an `emptyDir`, mounted at `/institution`. The
  `volume` value stays for any other source. The chart fails with both
  or with none (`make -C helm check-institution-source`).
- `docker-compose.deploy.yml` runs the app from published images. The
  frontend mounts the institution image directly, read-only (Docker 28
  or later).
- Each institution has its own repository and its own image. The app
  chart names no institution: an overlay or a compose host gives the
  image of its institution.
- The EPFL repository keeps its ConfigMap chart for one more release, as
  a fallback. The EPFL nodes pull the app images from the internal
  registry, and nobody tried a pull from ghcr yet. After dev proves the
  image path, the chart can leave.
- Kubernetes 1.35 can also mount the image as a volume, with no init
  container: `institutionAssets.volume.image` with
  `institutionAssets.subPath: institution`. Not tried on OpenShift yet.

## Rollout

The institution image with `offnet.html` needs an app version with this
change: an older frontend stops on a file name that it does not know.
The dev overlay changes the app chart version and the institution chart
version in one change.

1. Local: `frontend/docker/test-nginx.sh` and `docs/test-nginx.sh` cover
   inside, outside, an unknown value, two values and no header. The
   backend unit test covers the middleware.
2. Dev, stage and prod run the address check of 1.5.5 since 2026-12-14,
   and an outside client gets the page on stage and prod.
3. To move an overlay to the header: add `clientCheck.internalHeader`
   first. The 1.5.5 chart ignores it. When the chart with this change
   arrives, the render fails until `clientAllowlist` is deleted from the
   overlay, and the old pods keep the old check in the meantime.
4. After each move, from outside, these must give 403 or the info page:
   `/`, `/injectEnv.js`, `/api/v1/session`, `/docs/` and `/api/healthz`.
   Repeat with `-H 'X-EPFL-Internal: TRUE'`.

The EPFL page is `offnet.html` in the institution repository, version
1.1.0 of the institution chart.

## Open points

- The dev cluster has no public load balancer, so no request there
  carries the header and the check does nothing on dev.
- If the load balancer stops setting the header, every client passes and
  no error shows. An outside request to `/api/healthz` that answers 200 is
  the sign.
- The French texts other than the contact sentence are not approved.
- An open app shows API errors after a network change until a reload.
- A docs image from before this change has no `/healthz`, so the docs
  pods of the new chart do not get ready with it. Release the chart and
  the images together.
- `docker-compose.deploy.yml` is not tried with an OIDC login, and it
  keeps uploaded files inside the backend container, so an upgrade
  deletes them unless S3 is set. Issue #3250 owns the
  full Docker Compose deployment.

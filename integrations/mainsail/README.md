# Optional Mainsail panel

Mainsail's custom navigation supplies **links**, not a plugin API. This example
serves StrandWatch at the **same origin** as Mainsail. Two sidebar links open
Monitor and Settings. An optional local script displays them over the content
area while keeping Mainsail's toolbar and navigation. No edits to Mainsail's
bundle, external scripts, builds or automatic deployment.

**Prefer the [SSH tunnel](../../INSTALL.md) unless you need this.** The proxy
exposes camera images, event history and configuration changes to allowed
clients. Moonraker authentication does **not** automatically protect these
routes. A same-origin script or trusted client can also make requests; browser
origin checks are not authentication. Use only with a trusted Mainsail install,
trusted themes/scripts and a private network. Never port-forward this service.

## Manual installation (optional)

1. While idle, back up the current nginx config and theme navigation. Check
   for existing rewrites, authentication, filters, CSP and compressed HTML.
   This assumes nginx serves Mainsail at the origin root, sees the real client
   IP and terminates any TLS itself. **Do not use behind another proxy** that
   makes remote requests appear local. Keep any required authentication on the
   new locations too; protections inside another location won't carry over.
2. Keep StrandWatch on **127.0.0.1:8787**. Add `--mainsail` to your existing
   launch or [installer](../../INSTALL.md) options, preserving camera and mode
   flags. It changes CSP `frame-ancestors` from `'none'` to `'self'`, not the
   bind address. For an isolated trial with the normal service stopped:
   `.venv/bin/python strandwatch.py demo --mainsail` from the repository root.
   For links only, omit this flag and skip the HTML injection below.
3. Manually copy the four `.conf` files and `panel.js` here to a dedicated,
   admin-owned `/etc/nginx/strandwatch/` (not an auto-included directory).
   nginx must be able to read the script. Adjust paths if nginx's main config
   directory differs from `/etc/nginx`. Do **not** expose the checkout.
4. **Loopback only by default.** For LAN access, explicitly allow both the
   exact browser origin in `http.conf` (scheme, name/IP, non-default port,
   no trailing slash) and trusted client IPs in `access.conf` before `deny all`.
   For example, enable `https://printer.home.arpa` and `allow 192.168.1.42;`
   if those are your actual values. Prefer a single client over the commented
   home subnet. Use HTTPS; HTTP does not protect traffic from interception.
5. Add only these includes in the **existing** contexts, not new servers or
   replacement locations:

   | Context | Directive |
   | --- | --- |
   | `http {}`, before including site configs | `include strandwatch/http.conf;` |
   | Mainsail `server {}` | `include strandwatch/server.conf;` |
   | Location actually serving the Mainsail HTML shell (optional) | `include strandwatch/inject.conf;` |

   The last include needs nginx's HTTP sub module and an uncompressed HTML
   response containing `</head>`. Check for precompressed static files, a
   proxy serving compressed HTML, or cached shells. Don't disable compression
   globally. **Existing fan injection:** keep all `sub_filter` directives at
   the same level. A child defining even one stops inheriting the parent's
   substitutions. If the fan rule targets `</body>`, keep it unchanged and
   use our `</head>` rule alongside it. If both target the same tag, combine
   their replacements in one rule, preserving the old script and closing tag.
   Don't duplicate `sub_filter_once`, replace existing rules or inject at
   server scope (that can also modify StrandWatch HTML). If inherited filters
   or CSP conflict, use links only rather than weakening policy.
6. Have the administrator run `nginx -t` before reloading nginx; on failure
   restore the backup instead. Merge the **two objects** in this directory's
   [navi.json](navi.json) into Mainsail's `.theme/navi.json` array, retaining
   other entries. This is an alternative to the repo-root tunnel shortcut.
   Refresh Mainsail, bypassing any cached app shell.

## Checks and limitations

- Offline from this directory: `node --check panel.js && node test-panel.cjs`
  exercises routing, modifiers, layout, theme, cleanup and fallback with a
  simulated shell. No npm dependencies. Also validate your actual nginx config.
- Test manually in **demo mode** first. Open each link on desktop and mobile;
  check the right tab, drawer, light/dark theme, Back to Mainsail, Escape,
  normal navigation, fan controls and Open in tab. Test with injection disabled:
  links should load the dashboard directly. A Ctrl/Cmd-click also bypasses the
  panel. A blocked iframe can look blank; use Open in tab and verify CSP,
  `--mainsail`, and that no proxy adds `X-Frame-Options: DENY`.
- In DevTools verify GETs for `api/status`, `frame.jpg?frame=…` with preview
  adjustments, and event JPEGs. In demo only, try calibration and reset.
  The proxy allows POST only to `api/calibrate`, `api/reset` and `api/camera`;
  the backend checks JSON and enforces its own operating locks. Requests
  preserve browser metadata; only the upstream Host is fixed to loopback and
  Mainsail cookies and Authorization are stripped.
- Example read-only smoke checks from the nginx host with the default origin
  (adapt the origin and Referer together for TLS or non-default ports):

  ```sh
  base=http://127.0.0.1/strandwatch/
  curl -i -e "$base" "${base}api/status"                         # 200
  curl -i -e "$base" "${base}api/other"                          # 404
  curl -i -e "$base" "${base}api/reset"                          # 404 (GET)
  curl -i -H 'Sec-Fetch-Site: same-site' -e "$base" "${base}api/status" # 403
  curl -i -H 'Origin: https://other.invalid' "${base}api/status"  # 403
  ```

  Also verify denial from an unlisted client. Plain HTTP browsers may omit
  Fetch Metadata; reads then need matching Origin or Referer, except direct
  visits to the landing page. Writes always require matching Origin and
  `X-StrandWatch: 1`. Privacy settings suppressing headers can cause 403s.
- This is a presentation layer, not a Mainsail route or Settings plugin.
  It expects normal anchors and Vuetify's `.v-application .v-main` layout.
  The frame gets `?theme=dark&embedded=1` (or light) and optionally `#settings`.
  Theme is sampled on opening. The parent URL isn't rewritten; browser Back
  retains normal history behavior. Closing removes the frame, including
  unsaved edits, polling and page alerts; monitoring continues on the server.
  Test again after updates. Reconcile copied snippets manually.

## Uninstall

Remove only these two theme entries and the three includes (or just the added
script if filters were combined). Keep any pre-existing fan injection. Validate
and reload nginx, remove the dedicated copied files, and restart StrandWatch
with its original options without `--mainsail`. Refresh cached pages and verify
that no StrandWatch requests reach the service through Mainsail.

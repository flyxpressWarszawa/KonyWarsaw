# Hermes desktop browser

Isolated Chromium window with JavaScript, tabs, downloads, mouse and keyboard, served through noVNC. Python supervises Xvfb, Openbox, Chromium, x11vnc and websockify. All external routes except health require authentication. VNC and the Chrome debugging port bind only to localhost. Private browser state is ephemeral on free Render and is lost on restart. Do not treat free service storage as a password or document archive.

Set DESKTOP_SECRET to a cryptographically random secret of at least 32 characters. Render plan must remain free unless the owner approves a paid plan. Create a separate Docker web service with this directory as build context. Port defaults to 10000.

Sign in at / using the secret. An HttpOnly Secure SameSite=Strict cookie protects the desktop. Hermes calls POST /api with an Authorization Bearer header. Supported commands are tabs, open, back, forward, reload, click, type, key, screenshot and close. Supply the tab id for commands acting on a tab. No JavaScript evaluation endpoint is exposed. Browser actions are real external actions and must follow the owner's requested task.

Desktop URL after authentication is /vnc.html?autoconnect=1&resize=scale&path=websockify.

No Chrome, Edge or Microsoft proprietary binaries are modified or redistributed. Chromium and noVNC are installed from Debian packages. Internet Explorer is not included.

## Hermes Browser Extension 0.4.2

The build checks the pinned browser and companion trees from abundantbeing/hermes-browser-extension at a4058fa113269f3b0966abc192aaabb43f91b9a3. All 499 browser files and 24 companion files ship with the MIT license. The original manifest permissions, host patterns, content scripts, service worker and side panel are present. The build adds the stable extension key, a private bootstrap, full-page tab targeting and a Polish toolbar. A separate optional questionnaire uses the pinned MSW_HBE_CATALOG setting. Host policy still protects system files.

Use Alt+H on a site, or open the site alongside the main panel and select it in the toolbar. Choose Odczytaj kartę to attach a tab. Sterowanie reveals the controls and a selector generated from all 27 native tool schemas. The local adapter restricts navigation to public HTTPS, treats credential fields as sensitive, and allows only plain navigation keys. The local companion adapter handles browser tools, with no model or cloud credentials. The upstream extension can also connect to a separate compatible Hermes Agent gateway via Połącz AI. No connection to that gateway is implied by local health or control status. User approval prompts remain in place.

The companion accepts a fresh per-process credential over loopback and single-use WebSocket tickets. Its routes are never forwarded through the public service. The browser uses protected extension storage. No customer catalog or key belongs in this repository. Restore the previous restricted build with revision 24f232e30df6fc61571486a360e5a477d84cd1f6.

# Hermes desktop browser

Isolated Chromium window with JavaScript, tabs, downloads, mouse and keyboard, served through noVNC. Python supervises Xvfb, Openbox, Chromium, x11vnc and websockify. All external routes except health require authentication. VNC and the Chrome debugging port bind only to localhost. Private browser state is ephemeral on free Render and is lost on restart. Do not treat free service storage as a password or document archive.

Set DESKTOP_SECRET to a cryptographically random secret of at least 32 characters. Render plan must remain free unless the owner approves a paid plan. Create a separate Docker web service with this directory as build context. Port defaults to 10000.

Sign in at / using the secret. An HttpOnly Secure SameSite=Strict cookie protects the desktop. Hermes calls POST /api with an Authorization Bearer header. Supported commands are tabs, open, back, forward, reload, click, type, key, screenshot and close. Supply the tab id for commands acting on a tab. No JavaScript evaluation endpoint is exposed. Browser actions are real external actions and must follow the owner's requested task.

Desktop URL after authentication is /vnc.html?autoconnect=1&resize=scale&path=websockify.

No Chrome, Edge or Microsoft proprietary binaries are modified or redistributed. Chromium and noVNC are installed from Debian packages. Internet Explorer is not included.

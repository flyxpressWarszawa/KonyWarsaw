# Hermes desktop browser

Isolated Chromium window with JavaScript, tabs, downloads, mouse and keyboard, served through noVNC. Python supervises Xvfb, Openbox, Chromium, x11vnc and websockify. All external routes except health require authentication. VNC and the Chrome debugging port bind only to localhost. Private browser state is ephemeral on free Render and is lost on restart. Do not treat free service storage as a password or document archive.

Set DESKTOP_SECRET to a cryptographically random secret of at least 32 characters. Render plan must remain free unless the owner approves a paid plan. Create a separate Docker web service with this directory as build context. Port defaults to 10000.

Sign in at / using the secret. An HttpOnly Secure SameSite=Strict cookie protects the desktop. Hermes calls POST /api with an Authorization Bearer header. Supported commands are tabs, open, back, forward, reload, click, type, key, screenshot and close. Supply the tab id for commands acting on a tab. No JavaScript evaluation endpoint is exposed. Browser actions are real external actions and must follow the owner's requested task.

Desktop URL after authentication is /vnc.html?autoconnect=1&resize=scale&path=websockify.

No Chrome, Edge or Microsoft proprietary binaries are modified or redistributed. Chromium and noVNC are installed from Debian packages. Internet Explorer is not included.

## Local Hermes Browser Extension

The Docker build verifies the 0.4.2 extension directory against the reviewed SHA-256 tree digest, applies a local MSW profile, and runs a Chromium smoke test. Only the MIT extension from abundantbeing/hermes-browser-extension at a4058fa113269f3b0966abc192aaabb43f91b9a3 is used. No upstream installer, Node dependency installation, remote controller or companion service is required. The upstream license ships with the extension.

The optional MSW_HBE_CATALOG setting contains only the pinned JSON questionnaires. When configured, the first tab is the extension. Press Alt+H in the desktop to open the side panel, or use the context menu on a manually highlighted passage of an eligible HTTPS page. Input stays local. It is a questionnaire assistant, with no connection to a generative gateway. Existing authorized Hermes desktop calls can use the tab. Pages are never collected automatically. No debugger, file, download, network request interception or all-site permission is granted to the extension.

Remove the catalog setting and restart to restore the original start page with extensions disabled. Previous desktop revision 9c92c8c89ba86675f182141de2e8cf8bd1209103. Keep credentials and private data out of this repository.

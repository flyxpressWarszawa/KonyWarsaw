# Hermes desktop browser

Isolated Chromium window with JavaScript, tabs, downloads, mouse and keyboard, served through noVNC. Python supervises Xvfb, Openbox, Chromium, x11vnc and websockify. All external routes except health require authentication. VNC and the Chrome debugging port bind only to localhost. Private browser state is ephemeral on free Render and is lost on restart. Do not treat free service storage as a password or document archive.

Set DESKTOP_SECRET to a cryptographically random secret of at least 32 characters. Render plan must remain free unless the owner approves a paid plan. Create a separate Docker web service with this directory as build context. Port defaults to 10000.

Sign in at / using the secret. An HttpOnly Secure SameSite=Strict cookie protects the desktop. Hermes calls POST /api with an Authorization Bearer header. Supported commands are tabs, open, back, forward, reload, click, type, key, screenshot and close. Supply the tab id for commands acting on a tab. No JavaScript evaluation endpoint is exposed. Browser actions are real external actions and must follow the owner's requested task.

Desktop URL after authentication is /vnc.html?autoconnect=1&resize=scale&path=websockify.

No Chrome, Edge or Microsoft proprietary binaries are modified or redistributed. Chromium and noVNC are installed from Debian packages. Internet Explorer is not included.

## Hermes Browser Extension 0.4.2

The build checks the pinned browser and companion trees from abundantbeing/hermes-browser-extension at a4058fa113269f3b0966abc192aaabb43f91b9a3. All 499 browser files and 24 companion files ship with the MIT license. The original manifest permissions, host patterns, content scripts, service worker and side panel are present. The build adds the stable extension key, a private bootstrap, full-page tab targeting and a Polish toolbar. A separate optional questionnaire uses the pinned MSW_HBE_CATALOG setting. Host policy still protects system files.

Use Alt+H on a site, or open the site alongside the main panel and select it in the toolbar. Choose Odczytaj kartę to attach a tab. Sterowanie reveals the controls and a selector generated from all 27 native tool schemas. The local adapter restricts navigation to public HTTPS, treats credential fields as sensitive, and allows only plain navigation keys. The local companion adapter handles browser tools. With browser chat configured, the MSW central worker answers manual text turns using its existing local model. The desktop classifies browser requests before ordinary chat. Only the authenticated adapter calls the pinned tools. The upstream extension can also connect to a separate compatible Hermes Agent gateway via Połączenia. No connection to that gateway is implied by local health or control status. User approval prompts remain in place.

The companion accepts a fresh per-process credential over loopback and single-use WebSocket tickets. Its routes are never forwarded through the public service. The browser uses protected extension storage. No customer catalog or key belongs in this repository. Restore the previous restricted build with revision 24f232e30df6fc61571486a360e5a477d84cd1f6.

## Browser actions

Select a web tab and click Odczytaj kartę. Type Narzędzia for help. Use Pobierz kontekst for a single-use, session-bound context read. The composer accepts direct Polish commands such as "Pokaż listę kart" and "Przewiń w dół, potem odczytaj kartę". Prefix a single request with "AI: " to ask the central model to classify it. The model can choose a registered tool. Arguments come from the caller and the current controller. For an exact request use Sterowanie, select an action, enter its arguments and choose Wstaw do czatu. The user still sends the message. Only explicit read and scrolling steps can be chained, up to five at once.

Ten read, text processing and scroll actions can run immediately. The other seventeen require a second turn with a single-use confirmation, valid for two minutes in the same session and bound to the current browser target. Native controller approvals are independent and remain required. A mismatch, refusal or uncertain outcome is never treated as a success. Screenshots stay on the desktop and expire from the chat endpoint in two minutes. Page information, tool receipts and confirmation codes are excluded from language model history.

The build runs offline dispatcher tests for all 27 command schemas and tests the actual Chromium composer on an isolated fixture with a simulated model. Production routes contain no test switch.

## Central chat

The desktop also requires MSW_BROWSER_WAKE_URL pointing to the private notification handler over HTTPS. Both processes use the same randomly generated MSW_BROWSER_CHAT_SECRET (64 lowercase hex characters) configured outside source control. The desktop removes it from its environment before launching Chromium. Chat is optional. With no key the local browser tools work independently. Turns are bounded and held in RAM. Ordinary questions include up to four recent conversational exchanges. Classification uses one instruction and fixed examples. Do not submit customer data or credentials. The loopback endpoint remains protected by a per-boot credential.

A notification contains only a timestamp, random job ID and message authentication code. The central worker verifies the signal before contacting the desktop. A short-lived job is claimed once over HTTPS. Both requests and responses use signed messages, freshness checks and anti-replay protection. Completion requires a second, per-job lease. No remote execution, general proxy or unguarded chat URL is exposed. Remove the chat configuration and redeploy to return to browser-only mode.

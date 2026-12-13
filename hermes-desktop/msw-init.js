// Private, top-level extension page in the dedicated MSW Chromium profile.
(async () => {
  'use strict';
  if (window.top !== window || location.origin !== new URL(chrome.runtime.getURL('/')).origin) return;
  const token = globalThis.MSW_BOOT_TOKEN;
  Reflect.deleteProperty(globalThis, 'MSW_BOOT_TOKEN');
  if (typeof token !== 'string' || !token.trim() || /[\r\n]/.test(token)) throw new Error('boot');
  const [{ DEFAULT_SETTINGS }, saved, crypto] = await Promise.all([
    import('./lib/common.mjs'),
    import('./lib/saved-connections.mjs'),
    import('./lib/saved-connection-secrets-crypto.mjs'),
  ]);
  const local = chrome.storage.local;
  const id = 'msw-local';
  const gatewayUrl = 'http://127.0.0.1:8642';
  const response = await fetch(gatewayUrl + '/api/sessions', {headers: {Authorization: 'Bearer ' + token}, redirect:'error'});
  const initial = (await response.json()).sessions[0];
  if (!response.ok || !initial?.id) throw new Error('session');
  await saved.withSavedConnectionsLock(async () => {
    const previous = await local.get(['hermesBrowserSettings', saved.SAVED_CONNECTION_SECRETS_STORAGE_KEY]);
    const prefs = previous.hermesBrowserSettings || {};
    const savedConnections = Array.isArray(prefs.savedConnections) ? prefs.savedConnections.slice() : [];
    if (!savedConnections.some(entry => entry.id === id)) {
      savedConnections.push({ id, name: 'Hermes MSW', connection: {} });
    }
    const next = {
      ...DEFAULT_SETTINGS,
      ...(prefs.activeSavedConnectionId === id && prefs.gatewayUrl === gatewayUrl ? prefs : {}),
      savedConnections, activeSavedConnectionId: id,
      connectionSchemaVersion: DEFAULT_SETTINGS.connectionSchemaVersion,
      connectionMode: 'local', connectionTransport: 'local-api', gatewayMode: 'local-api',
      gatewayUrl, agentPorts: [8642], apiKey: token.trim(), tokenSource: 'manual',
      sessionStartupMode: 'resume-last', sessionId: initial.id, sessionTitle: initial.title,
      agentToken: '', connectionHeaders: [], lastConnectionTestedAt: 0,
      panelResidencyMode: 'global', includePageText: true, includeSelectedText: true,
      includeTabs: false, browserControlEnabled: false, browserControlDeveloperMode: false,
    };
    const packed = await saved.packSavedConnectionStorage(next, previous[saved.SAVED_CONNECTION_SECRETS_STORAGE_KEY]);
    const encrypted = packed[saved.SAVED_CONNECTION_SECRETS_STORAGE_KEY]?.[id];
    if (!crypto.isEncryptedSecretRecord(encrypted) || packed.hermesBrowserSettings.apiKey ||
        (await crypto.decryptSavedConnectionSecretBag(encrypted))?.apiKey !== next.apiKey) {
      throw new Error('storage');
    }
    await local.set({
      ...packed, hermesBrowserLocale: 'pl', hermesOnboardingCompleted: true, hermesBrowserIntroSeen: true,
    });
  });
  location.replace(chrome.runtime.getURL('sidepanel.html?panel=global'));
})().catch((e) => {
  document.title = "MSW init error " + (["storage","boot","session"].includes(e.message) ? e.message : e.name);
  document.documentElement.lang = 'pl';
  (document.body || document.documentElement).textContent =
    'Nie udało się bezpiecznie połączyć z lokalną bramą Hermesa MSW. Otwórz panel ponownie.';
});

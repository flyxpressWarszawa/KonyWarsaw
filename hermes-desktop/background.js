import {isRestrictedUrl,redactSensitiveText} from './lib/browser-context-protocol.mjs';
const menu='msw-read-selection';
chrome.runtime.onInstalled.addListener(async()=>{
  await chrome.contextMenus.removeAll();
  chrome.contextMenus.create({id:menu,title:'Przygotuj zgłoszenie w Hermesie MSW',contexts:['selection'],documentUrlPatterns:['https://*/*']});
});
chrome.action.onClicked.addListener(tab=>chrome.sidePanel.open({windowId:tab.windowId}).catch(()=>{}));
chrome.contextMenus.onClicked.addListener((info,tab)=>{
  if(info.menuItemId!==menu||info.editable||info.frameId||!info.selectionText||isRestrictedUrl(info.pageUrl))return;
  const {hostname,protocol}=new URL(info.pageUrl);
  if(protocol!=='https:'||!hostname.includes('.')||/(\.local$|\.internal$|\.localhost$|^[\d.]+$|\.chatgpt\.site$|(^|\.)(mail|accounts|admin|login|pay|bank)\.)/i.test(hostname))return;
  const text=redactSensitiveText(info.selectionText.slice(0,360)).slice(0,360);
  chrome.sidePanel.open({windowId:tab.windowId}).catch(()=>{});
  chrome.storage.session.set({mswDraft:{text,until:Date.now()+60000}});
});

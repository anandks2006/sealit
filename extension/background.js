/* Right-click "Save to Sealit" on any page or selection. */
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: 'sealit-save-page',
    title: 'Save page to Sealit',
    contexts: ['page'],
  });
  chrome.contextMenus.create({
    id: 'sealit-save-selection',
    title: 'Save selection to Sealit',
    contexts: ['selection'],
  });
});

function scrapePage() {
  var text = (document.body && document.body.innerText || '').slice(0, 200000);
  return { title: document.title || '', url: location.href, text: text };
}

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const cfg = await chrome.storage.local.get(['sealitUrl', 'sealitToken']);
  const base = (cfg.sealitUrl || '').replace(/\/+$/, '');
  const token = cfg.sealitToken || '';
  if (!base || !token || !tab?.id) return;
  let payload;
  if (info.menuItemId === 'sealit-save-selection' && info.selectionText) {
    payload = { title: 'Saved selection', text: info.selectionText, url: info.pageUrl };
  } else {
    const [{ result }] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: scrapePage });
    payload = result;
  }
  const fd = new FormData();
  fd.append('title', payload.title || 'Saved page');
  fd.append('raw_text', `${payload.text}\n\nSource: ${payload.url}`);
  try {
    await fetch(`${base}/api/evidence/`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body: fd,
    });
  } catch (e) {
    console.warn('Sealit save failed', e);
  }
});

/* Sealit Saver popup: scrape page text and POST it to the Sealit API
   with the user's API token (Authorization: Bearer …). The scraped
   function passed to executeScript must be fully self-contained. */
const baseInput = document.getElementById('base');
const tokenInput = document.getElementById('token');
const statusEl = document.getElementById('status');
const saveBtn = document.getElementById('save');

chrome.storage.local.get(['sealitUrl', 'sealitToken'], (cfg) => {
  if (cfg.sealitUrl) baseInput.value = cfg.sealitUrl;
  if (cfg.sealitToken) tokenInput.value = cfg.sealitToken;
});

function scrapePage() {
  var text = (document.body && document.body.innerText || '').slice(0, 200000);
  return { title: document.title || '', url: location.href, text: text };
}

async function saveCurrentTab() {
  const base = baseInput.value.trim().replace(/\/+$/, '');
  const token = tokenInput.value.trim();
  chrome.storage.local.set({ sealitUrl: base, sealitToken: token });
  if (!base || !token) { statusEl.className = 'err'; statusEl.textContent = 'Enter your Sealit URL and API token first.'; return; }
  saveBtn.disabled = true;
  statusEl.className = ''; statusEl.textContent = 'Saving…';
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    const [{ result }] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: scrapePage });
    const fd = new FormData();
    fd.append('title', result.title || 'Saved page');
    fd.append('raw_text', `${result.text}\n\nSource: ${result.url}`);
    const res = await fetch(`${base}/api/evidence/`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body: fd,
    });
    if (!res.ok) throw new Error(`Sealit returned ${res.status}. Check URL/token.`);
    statusEl.className = 'ok';
    statusEl.textContent = 'Saved to your Evidence Inbox — open Sealit to review it.';
  } catch (e) {
    statusEl.className = 'err';
    statusEl.textContent = `Failed: ${e.message}`;
  }
  saveBtn.disabled = false;
}

saveBtn.addEventListener('click', saveCurrentTab);

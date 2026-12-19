# Sealit Saver (browser extension)

One click on any receipt/invoice/order page sends its text to your Sealit
Evidence Inbox (you still review/confirm everything there).

## Install (unpacked, ~1 minute)
1. Chrome/Edge → `chrome://extensions` → enable **Developer mode** → **Load unpacked** → pick this `extension/` folder.
2. In Sealit: **Settings → API tokens → Create token** (name it e.g. "Browser extension"). Copy the token (shown once).
3. Click the Sealit Saver toolbar icon → paste your Sealit URL (e.g. `https://grunt-dab-fleshy.ngrok-free.dev` or your LAN URL) + the token → **Save this page**.
4. Right-click any page or selection → **Save to Sealit** works too.

## How it authenticates
The extension sends your personal API token as `Authorization: Bearer …`.
Tokens are stored in Sealit only as SHA-256 hashes; revoke anytime in
Settings → API tokens. The token lives in this browser's local storage —
treat it like a password for your registry.

# ADR 0008 – The practice page has its own sign-in

**Status:** Accepted
**Date:** 2026-12-28

`stc web` is meant to be reachable at a public address, but it shows private notes and spends paid AI and speech credits. So the app checks a password itself, in front of every route (`practice/gate.py`).

**Rejected: basic auth in Caddy.** It is less code, but the browser shows only a popup. Visitors should see what the site is and that it is private. It would also leave the app open to every other way in.

**Rules**

- Without a password the app answers only on this machine and on its Tailscale name. A public domain gets 403, so a proxy that is set up too early shows nothing.
- With a password every address needs it, because the `Host` header is the visitor's own claim.
- A login file that cannot be read closes the page. It never opens it.
- One password, no user names: there is one learner. The file holds a scrypt hash and the key that signs the cookie; a new password makes a new key, which signs out every device.
- Five wrong tries block an address for 15 minutes. The count is in memory, so a restart clears it.

**Known limit:** the limit is per address, so someone with many addresses gets more tries. A password of 12 or more characters that is used nowhere else is the real protection.

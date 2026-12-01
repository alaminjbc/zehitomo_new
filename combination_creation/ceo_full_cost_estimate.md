# Zehitomo Scraper — Full Cost Estimate & Ops Plan

---

## 1. Summary

We will pilot **Hostinger KVM-2** (2 vCPU / 8 GB) on our existing Hostinger account.

- Stable Chrome login / profiles / captcha / scrape → **finalize KVM-2**
- Unstable → decide next steps then (**no alternate provider planned yet**)

**Constraint:** Real **Google Chrome + logged-in profiles** (not Chromium-only / not shared hosting).

**This revision adds:** weekly safe volume (for client consent), LLM + VPN + infra as single planning figures, and dedup + single-sheet export plan.

---

## 2. Safe weekly volume (drives cost + client consent)

Volume is limited by **captcha / profile cooldown**, not by VPS CPU.

### Observed / assumed inputs

| Factor | Value | Source |
|--------|-------|--------|
| Contractors per successful combination | ~**2.7** (often 3) | Recent Tokyo `output.json` |
| Captcha cooldown | **3 days** / profile | `profile_status.json` / code default |
| Combos before captcha / window | **~5** / profile | Ops: one account can finish ~5 before captcha |
| Profiles (planning) | **3** | Typical healthy set |
| Usable windows / profile / week | ~**2** | 3-day cooldown (≈ 7/3–4) |

### Total Combinations calculation:

```
combos/week ≈ profiles × combos_per_window × windows_per_week
            ≈ 3 × 5 × 2 = 30
records/week ≈ combos/week × ~2.7 contractors
             ≈ 30 × 2.7 ≈ 81  (≈ 70–80 with a small buffer)
```

These **~70–80 records/week include duplicate contractors** (same person/shop can appear on more than one combination). Counts are raw extracted rows until dedup 

**Total combinations**
- = ~**25–30 combos/week** 
- = ~**70–80 contractor records/week** (incl. duplicates).

> We target **~70–80 contractor records/week** (including duplicates across combinations), capped by anti-bot / captcha. Volume is not guaranteed; if captcha rate rises we pause and rotate accounts.

---

## 3. Provider comparison (~8 GB class)

| Provider | Plan | vCPU | RAM | Disk | Approx $/mo | Fit |
|----------|------|------|-----|------|-------------|-----|
| **Hostinger** | **KVM-2** | 2 | 8 GB | 100 GB | **~$9-12 intro / ~$25 renew** | **Pilot / first choice** |
| Hostinger | KVM-1 | 1 | 4 GB | 50 GB | ~$6–12 | Too tight |
| **Contabo** | Cloud VPS 4 | 4 | 8 GB | 100 GB | **~$6–8** | Cheapest fallback; more ops risk |
| DigitalOcean | Basic 8 GB | 4 | 8 GB | 160 GB | ~$48 | Reliable |
| AWS Lightsail | 8 GB Linux | 2 | 8 GB | 160 GB | ~$44 | Simple AWS |
| AWS Lightsail | 8 GB **Windows** | 2 | 8 GB | 160 GB | ~$74 | Easier Chrome UI / captcha |
| Vultr | Regular 8 GB | 4 | 8 GB | 160 GB | ~$40 | Solid alt |
| Linode (Akamai) | 8 GB | 4 | 8 GB | 160 GB | ~$48 | Similar to DO/Vultr |

---
## 4. LLM cost per run (Gemini)

**Model in code:** `gemini-3.6-flash` (configurable via `GOOGLE_MODEL`)  
**Vision agent:** screenshot almost every step (`use_vision=True`)  
**Cap:** `MAX_STEPS = 250`

### Measured reference (one successful Tokyo combo — 2026-11-25)

From `output.json` → `llm_cost` (`cost_source: browser_use`):
```
"llm_cost": {
            "model": "gemini-3.6-flash",
            "steps": 26,
            "prompt_tokens": 318045,
            "completion_tokens": 24812,
            "total_tokens": 342857,
            "llm_calls": 27,
            "cost_usd": 0.182604,
            "cost_source": "browser_use",
            "cost_per_step_usd": 0.007023
          }
```
| Metric | Measured |
|--------|----------|
| Steps | **26** (light successful run) |
| Prompt / completion tokens | 318,045 / 24,812 |
| LLM calls | 27 |
| Cost / combination | **~$0.18** |
| Cost / step | **~$0.007** |
| **Total cost** | **~$0.18** |

### Total cost 
- Typical for a combination **30–50** steps needed
- So cost will be = **~$0.20–0.35/combo**. 

### Monthly LLM ( Assumed **~110–120 combos/month**)

**LLM cost ≈ $30–40/mo** 

---

## 5. VPN cost

| Assumption | Value |
|------------|--------|
| Stable VPN (prefer dedicated/residential-ish exit) | **~$10/mo** |

Hostinger’s datacenter IP is often blocked or rate-limited by Google / Zehitomo. VPN must stay **on for Chrome scrape traffic**.

**What worked in our tests**
- Bangladesh exit → Zehitomo + Gemini OK (VPN connected with Bangladeshi location)
- Germany exit → Gemini OK, Zehitomo empty/black page


Trying order:

- Datacenter IP only (Hostinger, no VPN) — pilot 3–5 combos.
- If blocked → VPN (Japan WireGuard, ~$10).
- If still blocked → dedicated / residential (discuss then; not planned yet).


---

## 6. Fixed monthly total

| Cost item | $/mo |
|-----------|------|
| VPS (Hostinger KVM-2) | **~$15** |
| VPN | **~$10** |
| Gemini LLM | **~$30–40** |
| **Total** | **~$55–65/mo** |

---

## 7. If Google login / profile / Cloudflare has issues on the VPS

**Plan:** keep Hostinger for compute; put **Chrome traffic** behind a **Japan static ISP / static residential IP** (same IP for login and scrape). Datacenter VPS IP alone is often challenged by Cloudflare mid-run.

### What we will do

1. **Pilot:** 1× Japan static ISP / static residential IP → wire Chrome (login + scrape) through it → **re-login** each Zehitomo profile via VNC on that IP.
2. **If accounts still clash on one IP:** scale to **1 static IP per active Zehitomo account**.
3. Keep built-in **account rotation + 3-day captcha cooldown** (proxy does not replace this).
4. Do **not** copy Mac Chrome profiles to the VPS — create/login profiles on the Linux/Docker environment.

### Ask / approval needed

- Budget + credentials for **JP static ISP / static residential** (host/port, auth, or whitelist our VPS IP).
- Confirm how many Zehitomo accounts we may run in parallel (drives how many static IPs).

### Success criteria for pilot (3–5 combos)

- Google / Zehitomo login OK through the static IP  
- Profile persists after container/VPS reboot  
- No Cloudflare wall mid-run (or rare enough to operate)  
- Captcha / account blocks handled by cooldown + rotate  
- Peak RAM OK on KVM-2  
- Output quality OK  

---

## 8. Client spreadsheet on Drive + local dedup (plan)

**Not in pilot week; scheduled after volume is stable.**

### Drive spreadsheet (client copy)

- Keep the **original client spreadsheet** (our working copy) in Google Drive.
- After each successful scrape, append new contractor rows and **sync that spreadsheet to Drive** (Drive sync already exists in the project; extend it to the client sheet format).

### Dedup (local, before Drive sync)

- Keep a **local copy** of the same spreadsheet on the machine/VPS.
- Before uploading to Drive, run a dedup function/script that checks:
  - `contractor_name` + `location`, and/or
  - Zehitomo `url_to_access_to_contractor`
- Skip or merge duplicates so Drive receives a cleaner sheet.
- Optionally report weekly: new vs duplicate counts (for client transparency).

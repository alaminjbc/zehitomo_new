from __future__ import annotations

import json

from app.config import START_URL
from app.services.options import answers_from_steps, format_steps_for_prompt


def build_task(
    *,
    service_name: str,
    service_url: str,
    combination_id: str,
    combination: dict,
    index: int,
    total: int,
) -> str:
    postal_code = combination.get("postal_code", "")
    steps = combination.get("steps") or []
    answers = answers_from_steps(steps)
    steps_text = format_steps_for_prompt(steps)

    return f"""
You are scraping Zehitomo with a saved Chrome profile (already logged in earlier).
This is {combination_id} ({index}/{total}) for service 「{service_name}」.

You MUST follow the fixed questionnaire answers below. Do NOT pick random options.
Do NOT skip steps. Do NOT invent answers.
Do NOT select answers out of order — match Exact answers list index 1, then 2, then 3, …
Ignore on-screen question wording / labels — only match the answer text in order.

Step count: {len(steps)}
Exact answers list (in order): {json.dumps(answers, ensure_ascii=False)}

SKIP homepage login pause:
- Do NOT call wait_for_manual_login because the top-right profile circle is
  missing or the header shows 「ログイン」.
- Always continue to the service page and questionnaire. Assume the saved
  Chrome profile is already logged in.

LOGIN / EMAIL GATE after postal (NOT captcha — do not call report_captcha):
After postal code / 「プロを見る」, Zehitomo sometimes shows a modal with:
  - green LINE login button
  - email / password text field
  - padlock icon
  - progress bar still around ~70%
→ Call wait_for_manual_login ONLY for that modal, wait for the human (VNC),
  then CONTINUE. Do NOT call report_captcha for it.

REAL CAPTCHA / CLOUDFLARE only (call report_captcha and STOP):
  - Full-page “Checking your browser” / “Verify you are human”
  - Cloudflare / Turnstile challenge that blocks the whole page
  - 「プロを見る」 does nothing after a real challenge page
Do NOT treat LINE + email field + padlock as Cloudflare.

Flow:
1. Go to {START_URL} (optional quick open — do not stop for login).
2. Go directly to the service page:
   {service_url}
3. Open the request form if needed (CTA / 「プロを探す」 / similar button).
4. Complete the questionnaire EXACTLY in this order (answers only, no labels):
{steps_text}
5. If the LOGIN / EMAIL GATE modal appears after postal → wait_for_manual_login,
   then continue.
   If a REAL captcha / Cloudflare page appears or 「プロを見る」 does nothing
   after a challenge → call report_captcha and STOP.
6. If 「前回の依頼を確認する」 and 「新しく依頼を出す」 appear,
   click 「新しく依頼を出す」. Then call wait_one_minute.
7. For EVERY contractor in the left list:
   - click name → chat opens
   - click name at top of chat → details
   - get location; get phone/email from chat (empty string if missing)
   - call extract_current_contractor
     → use its phone_number, email, and other_contractor_website_url
       (other_contractor_website_url = ONLY links from chat messages,
        not sidebar/header/footer; "" if none)
   - call find_url_to_access_to_contractor with that contractor_name
     → tool searches Google for: `{{contractor_name}} ゼヒトモ`
     → opens the first two organic Google result links and checks for
       zehitomo.com/profile/...
     → use its url_to_access_to_contractor
       ("" if none match; if Google captcha blocked search, keep the
        tool message as-is — do not replace with "")
     → tool already returns to the Zehitomo request page.
       Do NOT use go_back. Do NOT open the homepage.
       Continue with the NEXT contractor on the left list.
8. Return structured result with:
   - postal_code = `{postal_code}`
   - service = 「{service_name}」
   - combination_id = `{combination_id}`
   - contractors list, each with:
     contractor_name, location, phone_number, email,
     url_to_access_to_contractor, other_contractor_website_url
Do not invent data. Use "" when a field is missing.
"""

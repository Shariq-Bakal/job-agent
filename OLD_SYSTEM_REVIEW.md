# Review of the old system (`~/Desktop/linkedinmails`)

I read three files and did not run or change anything:
`all_jobs_linkedin_job_extractor.py`, `main.py` and `sendemailsupdated.py`.

> **Found a secret in `sendemailsupdated.py`.** A Gmail app password is hardcoded at
> line 546. It is not copied anywhere in this project. **Revoke it** in your Google account
> (Security → App passwords) and create a new one for `backend/.env`.

---

## 1. What each file does, in simple English

### `all_jobs_linkedin_job_extractor.py` (1,393 lines): the scraper
1. Opens Chrome with Playwright, using a saved profile (`./chrome_data`) so you are already
   logged in to LinkedIn.
2. Runs 7 LinkedIn content searches, one after another (MERN, React, Node, Python, Vue, Full
   Stack, Django). Each URL looks for `"<tech>" AND "hiring"` in posts from the last 24 hours,
   with the newest first.
3. For each search it loops. It clicks the "see more" buttons inside posts, reads every post
   with JavaScript run inside the page (`page.evaluate`), and scrolls the results panel.
4. Each post goes through these steps:
   - It is skipped if it mentions "TEN" (The Entrepreneurship Network).
   - It is kept if it has a "hiring" word and a tech word.
   - Regexes pull out an email, a job role, a company name and the years of experience.
5. A search stops after 120 seconds, or after 30 seconds with no new job.
6. All jobs that have an email are written to `all_tech_jobs.xlsx`, a colour-coded Excel
   file. TEN posts are logged to a JSON file.

**What it did well (kept in the new system):** the search URL with the past-24h and
newest-first filters, the narrowly scoped "see more" click (it avoids LinkedIn's top-nav
"More" button), the JavaScript that reads post text, author and headline, scrolling the real
results container, the inactivity timeout, and a persistent browser profile.

### `main.py` (81 lines): the runner
Runs the extractor and then the sender as two separate Python processes. It stops if the
first one returns a non-zero exit code.

### `sendemailsupdated.py` (605 lines): the sender
1. Reads `all_tech_jobs.xlsx` and finds the Email and Technology columns.
2. Removes emails already listed in `sent_emails_tech.json`, plus blanks and invalid formats.
3. A menu lets you choose to send by technology or to send everything.
4. Each technology has one fixed template (MERN, React, Node.js, Python, Vue.js, Full
   Stack, Django). Any other technology gets a default template.
5. For every recipient it opens a new Gmail SMTP connection, logs in, sends the template
   with the resume attached, then waits 5 seconds.
6. It adds each address it sent to to `sent_emails_tech.json`.

**What it did well (kept):** it remembers who was already emailed, uses Gmail SMTP with
STARTTLS, attaches the resume, writes a log file, and asks for confirmation before a run.

---

## 2. Bugs, weaknesses and risks, and how the new system fixes each one

Each item says where the problem is in the old code, whether I **confirmed** it by reading
the code, and what the new system does instead.

### The 13 known issues

| # | Problem | Where / evidence | Confirmed | Fix in the new system |
|---|---|---|---|---|
| 1 | **Job seekers' posts counted as hiring posts.** `hiring_keywords` includes `'looking for'`, `'opportunity'`, `'job'`, `'position'`, so "I'm looking for new opportunities as a React dev" passes. | extractor L68–72, `_is_job_post` L1324 | ✅ | `filters.is_job_seeker_post` rejects seeker phrases first. `has_hiring_signal` only accepts real hiring phrases and never counts "looking for" or "opportunity" on their own. The AI `classify_post` is a second check. |
| 2 | **Emails not lowercased, so the same recruiter gets emailed twice.** `seen_emails`, `drop_duplicates` and `sent_emails` are all case-sensitive, so `HR@X.com` and `hr@x.com` count as different people. | extractor L1302, sender L101/105 | ✅ | `filters.normalize_email` (lowercase, strip, drop trailing dot). `Job.email` is UNIQUE in the database, and the mailer also checks the `Application` table before every send. |
| 3 | **Fake emails accepted.** The only filter is image extensions, so `your.email@example.com`, `noreply@…` and `test@…` pass. | `extract_email` L370–377 | ✅ | `filters.extract_emails` blocks placeholder and system addresses (example., domain.com, yourname, your.email, email.com, test@, noreply, no-reply, sentry, wixpress) plus image and file endings in any letter case. |
| 4 | **No filter for senior roles, years or wrong tech, and "react" matches "reaction".** Matching is plain substring (`kw in text_lower`), so "reaction" contains "react" and "nodes" contains "node". Nothing checks seniority, Angular/.NET or years. The experience regex even returns "5 years" for "3-5 years". | `_is_job_post` L1324–1329, `extract_experience` L429 | ✅ | `find_reject_word` (whole words: senior, sr., lead, principal, architect, manager, unpaid, sales, c2c, w2, h1b, usc/gc, angular, .net). `min_years_required` ("3-5 years" → 3) is compared with `MAX_YEARS_EXPERIENCE`. `detect_technologies` uses regex word boundaries. |
| 5 | **The TEN filter blocks the normal word "ten".** Every TEN pattern runs with `re.IGNORECASE`, so "we have ten openings" is blocked. `\bT\s*E\s*N\b` also matches "ten". | `contains_ten` L351–356 | ✅ | `is_ten_post` matches `TEN` / `T.E.N` **case-sensitively** and "The Entrepreneurship Network" in any case. |
| 6 | **Company and role regexes extract junk** like "the eng" or "We Look". `re.IGNORECASE` turns `[A-Z]` into "any letter", so `(?:at\|with\|@)\s+([A-Z]…)` grabs lowercase fragments. The 4th role pattern grabs any 5–60 characters before "Developer". | `extract_company_name` L401–426, `extract_job_role` L380–398 | ✅ | The new code drops these regexes. `classify_post` (Qwen) extracts role and company into a validated Pydantic model, and a plain-Python junk guard stores `null` for anything over 60 characters or containing "looking", "opportunit", "join", "we ", etc. |
| 7 | **Gmail login for every email, only a 5 s delay, no daily limit, no per-company limit.** `send_email` creates a new `smtplib.SMTP` and calls `login()` for every message. | sender L376–384, `delay_seconds=5` L399/446 | ✅ | `mailer.Mailer` opens **one** connection per run and reconnects once if it drops. Delay is random between `MIN_DELAY_SECONDS` and `MAX_DELAY_SECONDS` (45–120 s), with `DAILY_LIMIT` (70) and `PER_DOMAIN_LIMIT` (2/day/company, excluding gmail/yahoo/outlook/hotmail). |
| 8 | **Keeps sending after a wrong password or network failure.** Every exception is caught, logged and followed by `time.sleep(2)` and the next recipient. A wrong password means one failed login per recipient. | sender L390–397, L435–437 | ✅ | `SMTPAuthenticationError` stops the run at once. `SMTPRecipientsRefused` marks only that job `bounced`. 3 network errors in a row stop the run. |
| 9 | **Resume sent as .docx with a generic file type** (`MIMEBase('application','octet-stream')`). If the file is missing, the email is still sent and still says "Please find my resume attached". | sender L365–374, L559 | ✅ | The PDF is attached as `application/pdf`. The send queue refuses to start if `RESUME_PATH` is missing or is not a `.pdf`. |
| 10 | **Same text sent to everyone, no personalization.** Each technology has one fixed body, "Dear Hiring Manager", and nothing about the actual post. | `create_tech_specific_email` L171–354 | ✅ | `agent.write_email` (Qwen) writes per job. It names their post and the role in the first line and picks 3 profile highlights that match the job's tech. Grok reviews it, and a human approves it. |
| 11 | **Sent log has no date, company or role, so no follow-ups.** `sent_emails_tech.json` is only `{"sent": [emails], "last_updated": …}`. | `_save_sent_log` L51–56 | ✅ | The `Application` table stores job_id, email, subject, sent_at, `follow_up_on` (= sent + 6 days), status and notes. `/tracker` lists follow-ups that are due. |
| 12 | **Extractor always exits with code 0.** `run()` returns normally after "no internet", "no profile", "not logged in" and any exception. `main.py` then runs the sender on the **old** Excel file. | extractor L1025–1052, `main.py` L67–72 | ✅ | There is no chained runner. Scraping is a background task with `GET /scrape/status` showing `error`. A logout raises `LoggedOutError` and the run stops with a clear message. Sending is a separate, human-triggered step on approved jobs only. |
| 13 | **Hardcoded password in the code**, along with the sender email and phone number. | sender L546–555 | ✅ | All secrets live only in `backend/.env`, which git ignores. `.env.example` has empty values. Personal details live in `data/my_profile.json`, which git also ignores. |

### Additional problems I found

| # | Problem | Where | Fix |
|---|---|---|---|
| 14 | **Email templates make claims the resume doesn't support.** Examples: "improved API response times by 75%", "98+ Lighthouse scores", "85%+ coverage", Celery, Redis, Socket.io, Pinia/Vue 3, "10+ endpoints", "saving 10+ hours weekly". The resume says "~75% route coverage" (tests), not latency. An interviewer who asks about them would catch this. | sender L189–343 | `my_profile.json` is built **only** from the resume PDF. `code_checks` rejects any number not in the profile, and Grok lists `made_up_claims`. |
| 15 | **"Currently, I am working at Accurate Source"** is now false: the resume says Apr 2024 – Jun 2026. | every template | Facts come from the profile, which records the end date. |
| 16 | **The sender is interactive** (`input()` menus and a yes/no prompt), and the extractor ends with `input("Press ENTER…")`. `main.py` can't run unattended; it hangs until a human types. | extractor L1041, sender L143/418/589 | The new code is an API and dashboard: every action is a button or HTTP call. |
| 17 | **The Excel file is overwritten each run** with only that run's jobs, so history and stats are lost. The extractor's `seen_emails` also resets every run. | `_save_results` L1347, `_create_formatted_excel` | SQLite keeps every post and job forever. `RawPost.text_hash` and `Job.email` are UNIQUE, so duplicates are skipped across runs. |
| 18 | **Duplicate-post detection uses the first 200 characters, and `seen_texts.clear()` runs on every search**, so the same post found by the "react" and "mern" searches is processed twice. | L1095, L1286 | `text_hash` = sha256 of the normalized first 300 characters, checked against the database. |
| 19 | **Only the first email in a post is used**, and an image filename like `logo@2x.PNG` passes because the extension check is case-sensitive. | `extract_email` L374 | Extensions are checked in lowercase, and all valid emails are found (the first valid one is used). |
| 20 | **Experience regex picks the upper bound.** "3-5 years" gives "5 years" (pattern 2 matches before the range pattern), and "founded 10 years ago" counts as experience. | `extract_experience` L431–436 | The range pattern is checked first, and "ago"/"old" are ignored. |
| 21 | **Emails, URLs and words are mixed when matching.** `hr@react.dev` makes a post "React". With the new reject words, `jobs@company.net` would be ".NET". | `_is_job_post` | Emails and URLs are removed before keyword checks. |
| 22 | **Anti-bot-detection browser flags** (`--disable-blink-features=AutomationControlled`, `--no-sandbox`) and fast 5 s gaps between searches make an account restriction more likely. Scraping is also against LinkedIn's terms, so it's a risk to your account. | `setup` L590–599, L1111 | No detection-evasion flags. Searches are 20–60 s apart, scrolls 2–5 s apart, and the run stops immediately on logout or checkpoint. Use it sparingly. |
| 23 | **Bad Excel rows break silently.** Bare `except:` blocks hide errors, and the failed-emails list exists only in memory. | sender L67, L392 | Errors are stored on the job (`reject_reason`) and in the send status. No bare `except`. |
| 24 | **Duplicate dictionary key** `'sender_email'` in `email_config` (harmless but sloppy). | sender L551/555 | Settings is a typed Pydantic class, so a duplicate field is impossible. |
| 25 | **No dry-run mode.** The first real run of any change sends real emails. | sender | `DRY_RUN=true` by default. Nothing connects to Gmail until you change it in `.env`. |
| 26 | **Pandas dependency just to read a spreadsheet**, plus a 200-line Excel formatter. | extractor | Replaced by SQLite and the dashboard table. |

---

## 3. Summary: old flow vs new flow

```
OLD:  scrape (regex) ──► Excel (overwritten) ──► same template ──► login+send per email, 5 s
NEW:  scrape ──► RawPost ──► filters.py (no AI) ──► Job
            ──► Qwen classify + write V1 ──► Grok review → V2 ──► code_checks
            ──► YOU approve ──► one SMTP connection, limits, 45–120 s, DRY_RUN default
            ──► Application row with follow_up_on
```

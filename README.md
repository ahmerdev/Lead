# 🚀 LeadRadar AI — Intelligent B2B Lead & Opportunity Engine

A production-ready SaaS application built with **Django**, **SQLite (`db.sqlite3`)**, **Tailwind CSS**, and **Alpine.js**.

---

## 🏗️ Architecture & Modules

```
lead_radar/ (C:\Lead-Generate)
├── manage.py
├── config/
│   ├── settings/
│   │   ├── base.py           # Core settings with db.sqlite3 & installed apps
│   │   ├── development.py    # Local dev settings
│   │   └── production.py     # Production settings
│   ├── urls.py               # Central routing
│   ├── wsgi.py
│   └── asgi.py
├── apps/
│   ├── accounts/             # Custom User, Multi-tenant Workspace & Memberships
│   ├── dashboard/            # SaaS Dashboard & Pipeline metrics
│   ├── leads/                # Lead Directory, CSV Importer, Lead Discovery Engine
│   ├── scanner/              # Real HTTP & Smart Fallback Website Health Auditor
│   ├── opportunities/        # Deterministic 100-pt Rule-Based Opportunity Engine
│   ├── ai_engine/            # Cold Outreach Pitch Generator (Gemini API + Smart Heuristic)
│   ├── crm/                  # Visual Kanban Board, Activity Notes & Scheduled Follow-ups
│   ├── outreach/             # Cold Outreach Campaigns & Review/Approval Queues
│   ├── proposals/            # Client Quotations & Printable Proposals
│   └── reports/              # Conversion Funnel & Industry Analytics
├── templates/                # Modular Django Templates + Tailwind CSS + Alpine.js
├── static/                   # Static CSS & JS assets
├── requirements.txt
├── sample_leads.csv          # Sample CSV for quick testing
├── .env
└── db.sqlite3
```

---

## ⚡ Quick Start

### 1. Activate Virtual Environment
```powershell
cd C:\Lead-Generate
.\venv\Scripts\Activate.ps1
```

### 2. Run Database Migrations
```powershell
python manage.py makemigrations accounts leads scanner opportunities ai_engine crm outreach proposals reports
python manage.py migrate
```

### 3. Create Superuser (Admin)
```powershell
python manage.py createsuperuser
```

### 4. Start Development Server
```powershell
python manage.py runserver
```
Visit: [http://127.0.0.1:8000/](http://127.0.0.1:8000/)

---

## 🌟 Key Highlights & Verification

1. **Deterministic Opportunity Scoring (0 - 100):**
   - Missing WhatsApp CTA: `+15`
   - No Online Ordering: `+20`
   - No Online Booking: `+15`
   - Missing Meta Description / Poor SEO: `+15`
   - Insecure / Missing SSL: `+15`
   - Broken Links / Technical issues: `+10`
   - Mobile Unresponsive: `+10`
   *(Score >= 70 = High Opportunity, 40-69 = Medium, <40 = Low)*

2. **AI Outreach Engine:**
   - Works immediately out of the box with intelligent consultative pitch templates.
   - If you set `GEMINI_API_KEY` in `.env`, it connects to Google Gemini 2.5 Flash for dynamic generation!

3. **Multi-Tenant Foundation:**
   - Every lead, campaign, audit, and proposal is strictly scoped to the active tenant's `Workspace`.

---

## 🤖 Client-acquisition automation (Auto Sequences + AI Research)

LeadRadar AI can now run the whole loop for Avexia Digital's 7 services
(Website, Custom Software/Django, Mobile Apps, ERP/POS/CRM, AI Automation, Shopify/E-commerce, SEO & Marketing):

1. **Find** leads (Find Leads / CSV import) and scan their websites.
2. **AI Research** (lead page > "Run AI Research", or `python manage.py research_leads`): reads the real
   website, finds the owner's email, social links and tech stack, and says which of the 7 services the
   business needs, with reasons and a personal opening line. Uses Claude when `ANTHROPIC_API_KEY` is set,
   otherwise Gemini, otherwise transparent built-in rules.
3. **Auto Sequences** (sidebar): multi-step email sequences sent from *your own* mailbox with daily limits,
   a send window, threaded follow-ups, an unsubscribe link and a suppression list.
   **Approval queue:** by default the first email to every lead is written and waits on the *Approvals* page.
   You read it, edit it and approve it; nothing is sent before that (change this per sequence: first email / every email / no approval).
   **Daily Searches:** save a lead search (industry + city) and it runs every day by itself, researches the new leads with AI
   and can enrol them in a sequence. Their first email still waits for your approval.
4. **Reply detection**: reads your inbox over IMAP, classifies replies (interested / not now / unsubscribe /
   bounce ...), stops the sequence, moves the lead in the CRM and suggests an answer. Suggested replies are
   never sent automatically. Set your *Meeting booking link* (Settings > Agency) and every Interested reply gets a
   ready answer that points to it.

### Setup

```powershell
pip install -r requirements.txt
python manage.py migrate
```

Set `SITE_URL` (and Settings > Public site URL) to your real address so client links never point to localhost.
Gmail needs IMAP enabled and an App Password.

### Run the sender every 15 minutes

```powershell
python manage.py run_automation                 # daily searches, then replies, then drafts/sends what is due
python manage.py run_discovery                  # only the daily lead searches (add --force to run them all now)
python manage.py run_automation --send-only     # skip the reply check
python manage.py run_automation --replies-only  # only check replies
```

On Windows use Task Scheduler; on Linux use cron, e.g. `*/15 * * * * cd /app && python manage.py run_automation`.
That single cron also sends **Email Marketing** campaign batches, publishes due **Social** posts and emails you about **Live Chat** messages that waited more than a minute.

### Tests

```powershell
python manage.py test
```

> No tool can guarantee clients. This system removes manual work and keeps outreach compliant;
> results still depend on your offer, the lead list quality and follow-up.

---

## 🌐 Public Agency Website (inbound clients)

LeadRadar finds businesses that already have websites (outbound). The **Agency Portfolio** menu (one menu for everything public) is the other half: a public
website (Home, About, Services, Portfolio, Case Studies, Contact, Free Website Audit) where clients who need a website,
software or SEO find you and send an inquiry.

* Dashboard → **Agency Portfolio** → click **Create my website** (adds starter text and your 7 services; edit everything).
* **Pages, Branding & Preview** (tabs): Home, About, Contact, Branding, SEO, Publish. A **live preview** of the real site sits beside the form
  (Desktop / Mobile switch, page selector) and updates as you type.
* **Branding**: site title, logo, favicon, brand and accent colour, heading/body colours, heading and body **font family** (16 Google fonts) and **font size**.
* **Services**, **Case Studies**, **Projects, FAQ & Reviews**: add / edit / hide / delete, all inside this one menu. Settings no longer has an FAQ tab.
* Description fields (About, Services, Case Study challenge/solution/results, project description, FAQ answer) use a **rich-text editor**
  (bold, italic, headings, lists, quote, links). The HTML is cleaned with an allow-list on save and again on display, so pasted scripts never run.
* Public address: `/site/<your-workspace-slug>/`. Tick **Show on my main domain** and visitors who open the root address
  of the app (e.g. https://lead.bytescentral.com/) see your website; you (logged in) still go to the dashboard.
* Old portfolio links already sent to prospects (`/portfolio/<slug>/`) keep working and now open the new portfolio page.
* Every inquiry becomes a **Lead** (source *Website Inquiry*, stage *Interested*, score 90) with a CRM note and a follow-up due today;
  you get an email if SMTP is set up. A website typed into the form is audited automatically by `run_automation`
  (private/internal addresses are never fetched).
* Spam protection: hidden honeypot field, signed form timer, per-IP (5/hour) and per-email (3/day) rate limits, CSRF.
  Behind nginx/cPanel set `BEHIND_PROXY=True` so the real visitor IP is used.
* The pages load Bootstrap 5.3 and Bootstrap Icons from the jsDelivr CDN and Google Fonts; all other CSS/JS is inline.
* Speed: pages are gzip-compressed, images lazy-load, one Google Fonts request contains only the fonts and weights you picked.

---

## 🎯 Gap Finder (big prospects who need a website / SEO / marketing)

Dashboard → **Gap Finder**. Two modes:

* **Search an area** (country, city, industry): asks OpenStreetMap for businesses with **no website listed**, estimates size from public tags
  (branches, brand, rooms, opening hours...), and saves only those with a phone or email.
* **Audit my list**: paste `name | website | city` lines (from LinkedIn, Google Maps, directories). Each site is really checked: HTTPS, mobile viewport,
  title, meta description, H1, social preview tags, structured data, analytics, ad pixel, social links, sitemap, image alt text, call to action,
  outdated copyright year, load time, free-builder sites. Private/internal addresses are never fetched.

Each lead gets a **gap score**, a **size estimate**, suggested services to pitch and a plain-language report (Lead detail page). WhatsApp / email buttons open a prepared message.
Honest limits: the size score is an estimate, not revenue; large companies almost always have a website, so the best finds are usually established local businesses with a missing or weak one; OpenStreetMap coverage differs by city.

---

## 📣 Social & Ads (Facebook, Instagram, Meta ads)

Dashboard → **Social & Ads** (tabs: Posts, Ads, Connection).

1. **Connection**: your Facebook Page ID, optional Instagram business account ID and ad account ID (`act_...`), and a Page access token from *your own* Meta app
   (`pages_manage_posts`, `pages_read_engagement`, `instagram_basic`, `instagram_content_publish`, `ads_management`). The token is stored encrypted and never shown again. **Save & test connection** checks each item for real.
2. **Posts**: write, attach an image, pick Facebook / Instagram, then *Save draft*, *Schedule* or *Publish now*. "Post ideas" builds drafts from your own published services and case studies
   (or asks your configured Claude/Gemini key). Instagram needs an image and a **public site URL** (Settings > Agency, or `SITE_URL`), because Instagram downloads the image from the internet.
   Scheduled posts are published by `python manage.py run_automation` (cron every 15 minutes); each post is claimed first so it can never be posted twice.
3. **Ads**: save a draft, **Create on Meta (paused)**, then **Go live** (asks you to confirm the daily budget). Nothing is spent before that. Pause, refresh results (views, clicks, spend) any time.
   Objectives: website visits or awareness. Meta reviews every ad and may reject it.

Set `META_GRAPH_VERSION` in `.env` if Meta retires the default API version (`v22.0`). Every call has a timeout, the token goes in the Authorization header, and Meta's error messages are shown in plain language.
**Not covered:** the Meta calls are unit-tested with mocked responses, but they have not been run against a live Meta account from here, and Meta app review/permissions are on your side. Run *Save & test connection* first and publish one test post before relying on it.
No tool can promise clients: ads and posts bring visibility, the offer and follow-up bring the work.

## 🗺️ Guide, Kanban, Email Marketing, Live Chat and worldwide discovery

After pulling this update run `python manage.py migrate` (new tables: email campaigns, live chat; new website chat settings; extra industries).

- **How it works (Guide)** — `/guide/` (sidebar, bottom). A flow chart of the whole system, when to use sequences vs email marketing vs social, the Kanban concept, a daily routine, a live setup checklist and the legal/honesty notes.
- **Sales Kanban** — `/crm/kanban/`. Seven stages: New, Contacted, Replied, Interested, Proposal sent, Won, Lost. Drag a card to another column (or use its *Move to…* menu, which also works on phones). Every move is saved and logged in the lead's timeline. Contacted/Replied/Interested/Proposal/Won/Lost also happen by themselves when an email goes out, a reply or chat arrives, a proposal is sent/accepted, or someone says no; automation never moves a lead backwards.
- **Email Marketing** — `/email-marketing/`. One announcement to a filtered audience (country, city, industry, stage, minimum score) with searchable multi-select pickers (every country; cities follow the chosen countries, and any city can be typed) and a live "how many will receive it" counter, a test email to yourself, a daily limit, a link to your website that counts clicks, and a required unsubscribe link (also the one-click `List-Unsubscribe` header). Unsubscribed and bounced addresses are suppressed for sequences too. Starting needs your SMTP, a *Public site URL* and a tick confirming you may email the contacts. Sequences are the personal 1-to-1 drip; marketing is the broadcast. Optional env var: `MARKETING_BATCH_PER_RUN` (emails per cron run, default 15).
- **Live Chat** — a chat bubble on your public website (Settings → Publish → *Live chat*) and an inbox at `/live-chat/`. Visitors leave a name/email and a message, the visitor becomes a lead (stage Replied, with a follow-up for today) and you answer from the dashboard. It uses plain HTTP polling, so it runs on ordinary cPanel hosting without websockets. The website must be published for the bubble to appear.
- **Worldwide discovery** — Find Leads now offers every country, any city you type, 60+ industries and a free-text business type (e.g. "tyre shop"). Data comes from OpenStreetMap, whose coverage is thin in some cities and often has no email; those leads still arrive with a phone or website.

Not legal advice: cold or bulk email rules differ by country (GDPR/PECR, CAN-SPAM, others). Keep daily limits low, warm the sending address up, set SPF/DKIM and check the rules of every country you email. Nothing here guarantees clients.

---

## 🤖 Auto Lead Agent (Google Maps, runs by itself)

Sidebar → **Auto Lead Agent** (`/auto-leads/`). An *agent* is a saved hunting job: what to search (e.g. `restaurant`, `dental clinic`), which cities, and how strict to be.
It opens a real browser (Playwright), searches **Google Maps**, reads every business (name, category, rating, reviews, phone, website), audits the website with the
Gap Finder checks and keeps only the **proper leads**:

* **Businesses that need a website, redesign, SEO, marketing or software** — no website, only a Facebook page, a dead / outdated / mobile-unfriendly site, no SEO basics,
  no analytics. Busy businesses of a type that usually runs on spreadsheets (restaurants, shops, clinics, schools, factories ...) also get *Custom Software / POS / ERP* as a pitch.
* **Agencies** (web, SEO, marketing, software houses) when you pick the Agencies / Both mode — partnership or white-label prospects.
* Your rules: minimum gap score, minimum rating, minimum reviews, phone-or-email required. Duplicates (same Maps place, website, phone or name + city) are skipped.

Leads arrive with source **Auto Lead Agent (Google Maps)**, a gap score, a size estimate (from Google review counts, not revenue), pitch services, a plain-language report,
WhatsApp / email buttons and (optionally) AI Research and enrolment in an Auto Sequence — the first email still waits for your approval.

### One-time setup (Windows PowerShell, in `C:\Lead-Generate`)

```powershell
pip install -r requirements.txt
playwright install chromium
python manage.py migrate
python manage.py maps_login        # optional: sign in to Google once in the agent's own browser window, then close it
```

`maps_login` saves your Google login in the agent's own browser profile (`.browser_profile/maps`), so later runs reuse it. (Chrome cannot share its everyday profile while it is open,
so the agent keeps its own.) To use the Chrome / Edge installed on the PC instead of the bundled Chromium set `AUTOLEADS_BROWSER_CHANNEL=chrome` (or `msedge`) in `.env`.
Set `AUTOLEADS_HEADLESS=False` to watch the browser work.

### Running it

* Press **Run now** on an agent — it runs in a separate background process and the page refreshes by itself. Each run has a log (Recent runs).
* Automatic: `python manage.py run_automation` (your existing 15-minute task) starts every agent that is due (default: once a day) without delaying email sending.
  Or only the agents: `python manage.py run_lead_agents --due` (add `--inline` to wait for them). One agent: `python manage.py run_lead_agents --agent 1`.
* `python manage.py run_lead_agents --check` tells you whether Playwright is installed.

### Honest limits

* Google changes the Maps page now and then. All selectors are in `apps/autoleads/maps_scraper.py` (`SELECTORS`, `EXTRACT_JS`), so a layout change is a one-place fix.
  The mechanics are tested against a local imitation of the page; they have not been run against live Google Maps from the build environment, so do a small first run (5 leads) and check the log.
* Reading Google Maps automatically is against Google's Terms of Service, and heavy use triggers an "unusual traffic" check (the run then stops with a clear message). Keep volumes low.
* Needs are measured from the real website — nothing is guessed — but a "gap" is a sales angle, not a guarantee the business will buy. Check cold-email rules in each country.

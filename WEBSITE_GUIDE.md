# UrbanFix Website — Code Guide

A beginner-friendly map of the `urbanfix-website` repo (Next.js). This is a
**read-only analysis** — it explains how the site works, its conventions, and
how the chatbot would eventually fit in. Nothing in the website repo was changed.

> Companion docs: see the website repo's own `docs/ARCHITECTURE.md`,
> `docs/DECISIONS.md` and `docs/TODO.md` for the authoritative rules.

---

## 1. What this repo is

The production marketing website for **UrbanFix IT Services LLP** — a
multi-page site (home, products, services, about, contact) with a hardened
contact form.

**Stack**
- **Next.js 16** (App Router, React Server Components) + **React 19**
- **TypeScript** (strict) + **Tailwind CSS v4**
- **Zod** for validation
- **Upstash Redis** for distributed rate limiting (with in-memory fallback)
- **Resend** for transactional email
- **Vitest** (unit) + **Playwright** (e2e)
- Deploys on **Vercel** per README (an `amplify.yml` is also present, and the
  origin guard allowlists Amplify/CloudFront hosts — confirm the real target).

---

## 2. Run locally

```bash
npm install
cp .env.example .env.local     # then fill values (see §4)
npm run dev                    # http://localhost:3000
```

Quality checks:

```bash
npm test          # Vitest unit tests
npm run test:e2e  # Playwright end-to-end
npm run lint      # ESLint (enforces architecture boundaries)
npx tsc --noEmit  # typecheck
npm run build     # production build
```

Node: README says 24.x; `package.json` engines `>=20.9.0`.

---

## 3. Environment variables

| Variable | Required | Purpose |
|---|---|---|
| `RESEND_API_KEY` | Prod | Resend API key for contact emails (dev simulates if missing). |
| `CONTACT_RECIPIENT_EMAIL` | No | Where enquiries go (default `urbanfixd@gmail.com`). |
| `RESEND_FROM_EMAIL` | No | Verified sender (default `onboarding@resend.dev`). |
| `UPSTASH_REDIS_REST_URL` / `UPSTASH_REDIS_REST_TOKEN` | Prod | Distributed rate limiting. |
| `NEXT_PUBLIC_SITE_URL` | Yes | Canonical URL; used for metadata, sitemap and **origin checks**. |
| `NEXT_PUBLIC_SHOW_PLACEHOLDERS` | No | Toggles placeholder/anonymised content. |
| `ALLOW_LOCALHOST_ORIGIN` | Test only | Allow localhost origins outside dev. |
| `PLAYWRIGHT_TEST` | Test only | Simulates email during e2e. |

`NEXT_PUBLIC_*` values are **inlined at build time** — changing them requires a
rebuild/redeploy.

Env is validated in `src/config/env.ts` (Zod) **lazily** so `next build` can run
in CI without production secrets (ADR 4).

---

## 4. Architecture & boundaries

```
src/
├── app/         Routing layer (App Router): pages + API route handlers
├── features/    Business domains (self-contained; imported only via index.ts)
├── components/  Shared, feature-agnostic UI
├── config/      Single source of truth for facts & configuration
└── lib/         Cross-cutting utilities (rate limiting, mail, SEO)
```

**Import rules (enforced by ESLint in `eslint.config.mjs`):**
1. Flow downward only: `app → features → components → lib/config`.
2. **A feature never imports another feature.**
3. `app` imports features only through their `index.ts`.
4. Server-only code (`import 'server-only'`) is isolated; only API routes may
   import `features/contact/server`.
5. Company facts (address, phone, email, links) come from `config/`, never
   hardcoded in components.

Why: keeps domains isolated, prevents accidental server code in client bundles,
and makes changes safe and testable.

---

## 5. Directory map

| Path | What lives here |
|---|---|
| `src/app/layout.tsx` | Root HTML shell, fonts, JSON-LD. Thin. |
| `src/app/(marketing)/layout.tsx` | Shared **Header + Footer** for marketing pages. |
| `src/app/(marketing)/page.tsx` | Home route → `features/home`. |
| `src/app/(marketing)/products/page.tsx` | Products hub; injects product mockups as props. |
| `src/app/(marketing)/products/<product>/page.tsx` | The 4 product pages. |
| `src/app/(marketing)/services/page.tsx` | Services page. |
| `src/app/(marketing)/about/page.tsx` | About page. |
| `src/app/(marketing)/contact/page.tsx` | Contact page. |
| `src/app/api/contact/route.ts` | POST handler → `features/contact/server`. |
| `src/app/sitemap.ts`, `robots.ts`, `not-found.tsx`, `globals.css` | SEO, 404, theme tokens. |
| `src/features/home` | Home content + section components. |
| `src/features/products/{hub,citiconn,impact-dashboard,archstudio,event-ticketing}` | Product content, components, SVG mockups. |
| `src/features/services` | Services content + page. |
| `src/features/about` | About content + page. |
| `src/features/contact` | Forms, Zod schema, and server-only submission logic. |
| `src/components/layout` | `Header.tsx` (client), `Footer.tsx`. |
| `src/components/ui` | `Button`, `Section`, `Reveal`, `Placeholder`, `CtaBand`, `MapEmbed`. |
| `src/config` | `site.ts`, `nav.ts`, `env.ts`, `flags.ts`. |
| `src/lib` | `rate-limit.ts`, `mailer.ts`, `seo.ts`, `cn.ts`. |
| `tests/unit` | Vitest: schema, honeypot, mailer, rate-limit, contact API. |
| `tests/e2e` | Playwright: navigation, motion, map, contact, visual tokens. |
| `scripts/capture-visuals.mjs` | Baseline visual capture. |
| `docs/` | Architecture, ADRs, TODOs. |
| `.agents/` | Internal agent rules (see §11). |
| `reference/` | Static design boards used for pixel fidelity. |

---

## 6. Request flows

### Page render (RSC-first)
```
app/(marketing)/<route>/page.tsx
  → feature index.ts (e.g. HomePage)
    → feature components
      → components/ui
        → config/* and lib/*
```

### Contact form (the closest analogue to our chatbot)
```
ProductDemoForm (client)
  → POST /api/contact           (JSON, same origin)
    → request-guard:
        content-type must be JSON
        origin allowlist (brand domains, localhost in dev, preview hosts)
        body ≤ 20 KB
        parse JSON
        resolve client IP
      → sendEnquiry:
        rate limit (5 / 10 min / IP; global 20/hr, 80/day)
        honeypot → silent 200 (no email)
        Zod validate the payload
        compose HTML (escaped)
        send via Resend
        record global quota
      → JSON { success, message, errors }
```
**Security layers to mirror for chat:** origin check, body-size limit, Zod
validation, rate limiting, honeypot, server-only boundary.

---

## 7. File-by-file (key files)

### App layer
- **`app/layout.tsx`** — fonts (Montserrat, Inter), global CSS, Organization
  JSON-LD. Thin shell for all routes.
- **`app/(marketing)/layout.tsx`** — renders `<Header/>`, `<main>`, `<Footer/>`.
- **`app/(marketing)/<route>/page.tsx`** — one-line routes that call a feature's
  exported page component and metadata.
- **`app/api/contact/route.ts`** — delegates to `handleContactRequest`; returns a
  safe 500 on unexpected errors.

### Features
- **`features/home`** — `content.ts` (hero, two ways, transparency, how we
  start) + `HomePage` and section components.
- **`features/products/*`** — each product has `content.ts`, a page component,
  and SVG `mockups/`. The **hub** receives mockups as props/slots from the route
  layer to preserve feature isolation.
- **`features/services`** — pillars (dedicated teams, agentic AI), industries,
  comparison table (behind a flag), engagement steps.
- **`features/about`** — values, founder, location.
- **`features/contact`** — the most complex feature:
  - `schema.ts` — Zod discriminated union for **product-demo** and
    **engineering-services** forms (+ `honeypot`).
  - `components/` — `ContactPage`, `ContactTabs` (accessible tabs), the two
    forms.
  - `server/send-enquiry.ts` — rate limit → honeypot → validate → email.
  - `server/request-guard.ts` — origin/content-type/size/JSON/IP checks.
  - `index.ts` exports client-safe items; `server/index.ts` is server-only.

### Components
- **`components/layout/Header.tsx`** — client nav, active links, mobile drawer,
  ESC/scroll handling, a11y.
- **`components/layout/Footer.tsx`** — server component driven by config.
- **`components/ui/*`** — reusable primitives (`Button`, `Section`, `Reveal` for
  scroll animations, `Placeholder`, `CtaBand`, `MapEmbed`).

### Config & lib
- **`config/site.ts`** — company facts (name, address, phone, email, WhatsApp,
  maps, copyright). Single source of truth.
- **`config/nav.ts`** — header/footer links, product catalog, sitemap routes.
- **`config/env.ts`** — Zod-validated, lazy server env.
- **`config/flags.ts`** — `SHOW_PLACEHOLDERS`.
- **`lib/rate-limit.ts`** — Upstash `INCR`/`EXPIRE` when configured, else
  in-memory sliding window; contact limits 5/10min/IP + global caps.
- **`lib/mailer.ts`** — Resend transport + HTML escaping; dev/test simulation.
- **`lib/seo.ts`** — Organization JSON-LD.
- **`lib/cn.ts`** — Tailwind class merge helper.

---

## 8. Security model

- **CSP** in `next.config.ts`: `default-src 'self'`, `connect-src 'self'`,
  `frame-ancestors 'none'` (currently **Report-Only**). Any cross-origin fetch
  would need CSP changes — a same-origin API proxy avoids that.
- **Security headers:** HSTS, `nosniff`, referrer policy, permissions policy.
- **Origin allowlist** for the contact API (brand domains, preview hosts).
- **Body-size cap** (20 KB) + **Zod validation** + **honeypot**.
- **Rate limiting** via Upstash (distributed) with in-memory fallback.
- **Server-only boundary** prevents secrets/server logic leaking to the client.

---

## 9. Testing & CI

- **Unit (Vitest):** contact schema, honeypot, mailer, rate-limit, contact API.
- **E2E (Playwright):** navigation, motion, map embed, contact, visual tokens.
- **CI (`.github/workflows/ci.yml`):**
  `npm ci` → `npm audit` → `tsc --noEmit` → `eslint` → `vitest` → `next build`
  → Playwright (with `PLAYWRIGHT_TEST=1`).
- **Dependabot** is configured.

---

## 10. Conventions

- **ADRs** (`docs/DECISIONS.md`): feature refactor, 404 handling, server/client
  contact boundary, lazy env validation, honeypot silent-200, Tailwind token
  consolidation, Google Maps iframe.
- **`AGENTS.md`** warns that **Next.js 16 has breaking changes** — read
  `node_modules/next/dist/docs/` before writing code.
- **`.agents/rules/ponytail.md`** — "lazy senior dev": smallest complete change,
  reuse existing patterns, no unneeded abstractions, add validation/security/
  accessibility, write a small test for non-trivial logic.

---

## 11. Known content TODOs (from `docs/TODO.md`)

- Replace anonymised case studies/logos on the home page after sign-off.
- Source for the Bangalore/Pune/Ahmedabad comparison table (behind flag).
- Real Impact Dashboard metrics/insight copy.
- Real ArchStudio project title; Event Ticketing stats.
- About page: founder photo/name/bio and team cards.

---

## 12. Chatbot integration analysis (read-only — not implemented)

### The key constraint
The browser must not call the Python API directly because:
- **CSP `connect-src 'self'`** blocks cross-origin requests, and
- it avoids CORS and exposing the API URL/key.

**Recommended:** add a **same-origin Next.js API route** that proxies to the bot:
```
widget (client) → POST /api/chat (same origin)
  → Next route handler (server-only) → Python FastAPI /chat
```

### Where things would go (following repo rules)
- **API route:** `src/app/api/chat/route.ts` (allowed to import server-only
  code, like `api/contact`).
- **Proxy logic:** a server-only module (e.g. `src/features/chat/server/` or a
  `src/lib/` client) that calls `CHAT_API_URL`.
- **Widget UI:** a client component exported via a feature `index.ts`, e.g.
  `src/features/chat/` (or a shared `components/chat/`), mounted in
  `src/app/(marketing)/layout.tsx` (all marketing pages) or
  `src/app/layout.tsx` (every page, incl. 404).
- **Env:** add a server-only `CHAT_API_URL` (+ optional `CHAT_API_TOKEN`) to
  `src/config/env.ts` and `.env.example`.
- **Rate limiting:** mirror `lib/rate-limit.ts` (Upstash) with chat-specific
  limits; body-size + origin checks like the contact route.
- **Tests:** Vitest for the proxy route; Playwright for the widget.

### Two backend options
- **Option A (recommended now):** keep the **Python FastAPI** bot and add the
  Next.js proxy + widget. Smallest change; reuses everything we built.
- **Option B (long-term):** port the bot to **TypeScript** and reuse the site's
  **Upstash Redis + Resend** directly. More work, but one stack.

### Notes
- Reusing Upstash/Resend is only trivial in **Option B**; in Option A the Python
  service keeps its own Redis/email config.
- `connect-src 'self'` means **no CSP change** is needed if we proxy same-origin.
- Follow the repo's **feature isolation** and **server-only** rules; the ESLint
  config will enforce them.

---

## 13. Suggested reading order

1. `docs/ARCHITECTURE.md` + `eslint.config.mjs` (the rules).
2. `src/app/(marketing)/layout.tsx` and one route page (how pages compose).
3. `src/config/site.ts` + `nav.ts` (facts/links).
4. `src/features/home/content.ts` + `HomePage` (feature pattern).
5. `src/features/contact/*` (forms → API → server → email) — closest to chat.
6. `src/lib/rate-limit.ts` + `mailer.ts` (infra).
7. `tests/` + `.github/workflows/ci.yml` (quality gates).
8. `next.config.ts` (security headers/CSP).

---

## 14. Glossary

- **RSC** — React Server Components (rendered on the server by default).
- **Route group** — `(marketing)` groups routes sharing a layout.
- **Feature** — a self-contained domain folder under `src/features`.
- **Server-only** — a module that must never be bundled to the client.
- **ADR** — Architectural Decision Record (why a choice was made).
- **CSP** — Content Security Policy (browser resource restrictions).
- **Honeypot** — hidden field that traps bots.
- **Zod** — runtime schema validation library.

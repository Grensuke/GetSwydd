# GetSwydd — Design System Specification (Draft v1.0)

> **Status:** Draft for Hero's approval (M0 Gate). No product UI screens may be built until this design system and the `/styleguide` route are approved.

---

## 1. Design Direction & Philosophy

- **Feeling:** Calm, confident, modern. Job hunting is stressful; GetSwydd reduces overwhelm by prioritizing ("Here are your best 5 today") instead of dumping an unfiltered firehose. Think of the crisp precision of Linear and Vercel paired with the warmth of a friendly student companion.
- **Information Density:** Structured and scannable where decisions happen (fit ring, matched/missing skills, deadline badge, evidence pane); generous whitespace everywhere else.
- **Strict Visual Restraints:**
  - **One restrained accent only:** Brand Indigo (`#4F46E5` light / `#818CF8` dark).
  - **No** rainbow gradients, **no** glassmorphism, **no** emojis used as UI icons, **no** stock photography.
  - A single subtle radial aura/grain is permitted on the **landing page hero** and nowhere else.
  - **Dark mode is first-class:** Every surface, border, badge, and focus ring is calibrated independently in OKLCH — never a lazy color inversion.

---

## 2. Brand Identity & Wordmark

### 2.1 Concept
- **Symbol:** A clean `28x28` rounded-square monogram (`rx="7"`) containing a minimal geometric **"G" compass/spark arc** with an upward-right vector pointer — evoking guided discovery ("found while you sleep") without cliché briefcases or magnifying glasses.
- **Wordmark:** `GetSwydd` set in **Geist Sans**, weight `600`, tracking `-0.03em`, tight optical pairing with the mark (`10px` gap).
- **Favicon:** `32x32` simplified monogram on `#4F46E5` rounded tile (`rx="8"`) with `#FFFFFF` stroke so it stays crisp at `16x16` browser tab sizes.

### 2.2 Master SVG Specification (`28x28` Mark)
```xml
<svg width="28" height="28" viewBox="0 0 28 28" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
  <rect width="28" height="28" rx="7" fill="currentColor" class="text-accent"/>
  <path d="M19.5 11.2A6.5 6.5 0 1 0 20.2 15.5H14.5" stroke="#FFFFFF" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
  <circle cx="19.5" cy="8.5" r="1.75" fill="#FFFFFF"/>
</svg>
```
*(In dark mode, `#818CF8` tile uses `#0B0D14` stroke/dot for 6.51:1 contrast.)*

---

## 3. Color Tokens (OKLCH + Calibrated Hex)

Defined in `frontend/src/styles/tokens.css` using CSS custom properties and exposed to Tailwind CSS v4 via `@theme inline`.

| Semantic Token | CSS Variable | Light Hex | Light OKLCH | Dark Hex | Dark OKLCH | Usage |
|---|---|---|---|---|---|---|
| Background | `--bg` | `#FAFAFB` | `oklch(0.985 0.002 264)` | `#0B0D14` | `oklch(0.155 0.015 268)` | App canvas |
| Surface (card) | `--surface` | `#FFFFFF` | `oklch(1 0 0)` | `#12151F` | `oklch(0.195 0.02 268)` | Cards, drawers, detail pane |
| Surface Muted | `--surface-muted` | `#F3F4F8` | `oklch(0.964 0.006 268)` | `#181C29` | `oklch(0.228 0.022 268)` | Inputs, missing chips, subtle wells |
| Border | `--border` | `#E6E8EF` | `oklch(0.922 0.009 266)` | `#252A3A` | `oklch(0.285 0.024 268)` | 1px primary structural dividers |
| Text Primary | `--text` | `#0F1222` | `oklch(0.185 0.028 268)` | `#ECEEF6` | `oklch(0.945 0.012 268)` | Headings, titles, body |
| Text Muted | `--text-muted` | `#5B6178` | `oklch(0.495 0.032 268)` | `#9AA1B8` | `oklch(0.708 0.028 268)` | Captions, metadata, secondary copy |
| Accent (Brand) | `--accent` | `#4F46E5` | `oklch(0.511 0.228 277)` | `#818CF8` | `oklch(0.685 0.165 277)` | Primary CTA, active tab, focus ring |
| Accent Soft | `--accent-soft` | `#EEF0FF` | `oklch(0.952 0.024 277)` | `#1C1F3D` | `oklch(0.255 0.062 277)` | Matched skill chips, active nav bg |
| Success / High Fit | `--success` | `#059669` | `oklch(0.596 0.145 163)` | `#34D399` | `oklch(0.772 0.148 163)` | Icons, FitRing stroke, borders |
| Success Text | `--success-text` | `#047857` | `oklch(0.508 0.128 163)` | `#34D399` | `oklch(0.772 0.148 163)` | Badge & status text on soft/card surfaces |
| Success Soft | `--success-soft` | `#ECFDF5` | `oklch(0.972 0.022 163)` | `#0F2922` | `oklch(0.255 0.052 163)` | High-fit pill background |
| Warning / Deadline Soon | `--warning` | `#D97706` | `oklch(0.666 0.158 58)` | `#FBBF24` | `oklch(0.828 0.165 82)` | Icons, borders (closes in 2–7 days) |
| Warning Text | `--warning-text` | `#B45309` | `oklch(0.555 0.146 49)` | `#FBBF24` | `oklch(0.828 0.165 82)` | Badge & warning text on soft/card surfaces |
| Warning Soft | `--warning-soft` | `#FFFBEB` | `oklch(0.980 0.022 85)` | `#2D220D` | `oklch(0.265 0.055 75)` | Warning badge background |
| Danger / Due Now | `--danger` | `#E11D48` | `oklch(0.586 0.224 12)` | `#FB7185` | `oklch(0.712 0.175 12)` | Icons, borders (closes today/tomorrow) |
| Danger Text | `--danger-text` | `#BE123C` | `oklch(0.514 0.205 12)` | `#FB7185` | `oklch(0.712 0.175 12)` | Badge & urgent/destructive text |
| Danger Soft | `--danger-soft` | `#FFF1F2` | `oklch(0.968 0.018 12)` | `#2F141D` | `oklch(0.245 0.065 12)` | Urgent deadline / danger well |

**Contrast Verification (WCAG 2.2 AA: ≥ 4.5:1 normal text, ≥ 3:1 UI components):**
- **Light mode:**
  - `--text` (`#0F1222`) on `--surface` (`#FFFFFF`): **18.59:1** (`17.82:1` on `--bg` `#FAFAFB`)
  - `--text-muted` (`#5B6178`) on `--surface` (`#FFFFFF`): **6.13:1** (`5.58:1` on `--surface-muted` `#F3F4F8`)
  - `#FFFFFF` on solid `--accent` button (`#4F46E5`): **6.29:1** (`--accent` on `--accent-soft` `#EEF0FF`: **5.55:1**)
  - `--success-text` (`#047857`) on `--success-soft` (`#ECFDF5`): **5.21:1** (`5.48:1` on `--surface`)
  - `--warning-text` (`#B45309`) on `--warning-soft` (`#FFFBEB`): **4.84:1** (`5.02:1` on `--surface`)
  - `--danger-text` (`#BE123C`) on `--danger-soft` (`#FFF1F2`): **5.72:1** (`6.29:1` on `--surface`)
- **Dark mode:**
  - `--text` (`#ECEEF6`) on `--surface` (`#12151F`): **15.72:1** (`16.75:1` on `--bg` `#0B0D14`)
  - `--text-muted` (`#9AA1B8`) on `--surface` (`#12151F`): **7.08:1** (`6.60:1` on `--surface-muted` `#181C29`)
  - `#0B0D14` on solid `--accent` button (`#818CF8`): **6.51:1** (`--accent` on `--accent-soft` `#1C1F3D`: **5.36:1**)
  - `--success-text` (`#34D399`) on `--success-soft` (`#0F2922`): **8.03:1**
  - `--warning-text` (`#FBBF24`) on `--warning-soft` (`#2D220D`): **9.34:1**
  - `--danger-text` (`#FB7185`) on `--danger-soft` (`#2F141D`): **6.30:1**

**Button & Badge Surface Rule:** Solid primary buttons use `#4F46E5` with `#FFFFFF` text in light mode (`6.29:1`) and `#818CF8` with `#0B0D14` text in dark mode (`6.51:1`). Semantic badges pair the `--*-text` tokens (`#047857`, `#B45309`, `#BE123C` in light mode) on `--*-soft` backgrounds while retaining `--success` (`#059669`), `--warning` (`#D97706`), and `--danger` (`#E11D48`) for icons, FitRing strokes, and borders.

---

## 4. Typography

- **Primary Sans:** `Geist` (`next/font/google` -> `--font-geist-sans`)
- **Monospace:** `Geist_Mono` (`next/font/google` -> `--font-geist-mono`) — used strictly for fit scores, stipends/salaries, dates, deadline counts, skill counts, and technical tags (`font-variant-numeric: tabular-nums`).
- **Strict Type Scale (px):** `12, 14, 16, 18, 20, 24, 30, 36, 48, 60` — **no off-scale font sizes allowed.**
- **Body Line Height:** `1.5` (`24px` on `16px`, `21px` on `14px`).
- **Heading Tracking:** `-0.03em` on `36–60px`, `-0.02em` on `20–30px`, `-0.01em` on `16–18px`.
- **Weight Discipline:** Maximum **two weights** per screen region (typically `400` Regular + `500` Medium or `600` Semibold; `700` reserved only for hero display if needed).

---

## 5. Layout, Spacing, Shape & Elevation

- **Spacing Grid:** Strict `4px` base unit (`4, 8, 12, 16, 20, 24, 32, 40, 48, 64, 80, 96 px`).
- **Container Max Width:** `1120px` centered (`px-4` mobile, `px-6` tablet/desktop).
- **Card Padding:** `20px` on mobile (`< 768px`), `24px` on desktop (`>= 768px`).
- **Border Radius:**
  - Cards, panes, modals: `12px`
  - Inputs, buttons, nav items, evidence highlight blocks: `8px`
  - Skill chips, status pills, deadline badges: `9999px` (full pill)
- **Elevation Strategy:** Borders (`1px solid var(--border)`) do 95% of visual separation. Layered shadows are reserved strictly for floating layers (dropdowns, popovers, bottom sheets, toasts):
  - Light `--shadow-float`: `0 4px 16px -2px rgba(15, 18, 34, 0.08), 0 1px 3px rgba(15, 18, 34, 0.05)`
  - Dark `--shadow-float`: `0 8px 24px -4px rgba(0, 0, 0, 0.5), 0 0 0 1px rgba(255, 255, 255, 0.06)`
- **Focus Ring:** `2px solid var(--accent)` with `2px` offset (`outline-offset: 2px`), visible only on `:focus-visible`.

---

## 6. Motion & Micro-Interactions (`motion/react`)

- **Duration & Curve:** `150ms–250ms`, `cubic-bezier(0.16, 1, 0.3, 1)` (ease-out). Never decorative or bouncy.
- **Signature Animations:**
  1. **Parsing Reveal:** Sequential phase indicator + staggered skill chip pop-in (`25ms` stagger, `y: 6 -> 0`, `opacity: 0 -> 1`).
  2. **FitRing:** Radial SVG `stroke-dashoffset` animates from `0` to target score **once** on initial mount (`500ms ease-out`), paired with number count-up once.
  3. **List Actions:** Smooth `layout` exit/reorder transition when dismissing or saving a job card.
  4. **Evidence Linking:** Smooth `150ms` highlight flash on the matching snippet inside the resume pane + `scrollIntoView({ block: 'nearest', behavior: 'smooth' })`.
- **Accessibility:** All animations wrapped in `<MotionConfig reducedMotion="user">` + CSS `@media (prefers-reduced-motion: reduce)` fallback disabling transforms/durations.

---

## 7. Iconography & Custom Visuals

- **Icon Library:** `lucide-react`, uniform `strokeWidth={1.75}` (`16px` inline/chips, `18px` nav/buttons, `20px` headers).
- **Company Initial Avatars:** Generated deterministically from `hash(company_name) % 6` using 6 subtle neutral-tinted surface hues (`slate`, `indigo`, `emerald`, `amber`, `rose`, `violet` at soft 10% tint) with crisp 2-letter uppercase initials (`36x36` or `40x40`, `8px` radius, `1px` border). Never fetch external company logos that can 404.
- **Empty State Illustrations:** Bespoke minimalist `120x88` SVG line-art illustrations using `1.5px` `--border` / `--text-muted` strokes and `--accent-soft` accents (e.g., empty matches radar, empty saved bookmark stack, inbox zero bell).

---

## 8. Component Inventory & State Coverage

Every interactive component in `src/components/ui/` and `src/components/` MUST implement all 9 states (`default`, `hover`, `focus-visible`, `active`, `disabled`, `loading`, `empty`, `error`, `success`) and survive long text + `320px` width + `200%` zoom:

1. **Primitives (shadcn/ui Radix, restyled):** `Button`, `Input`, `Textarea`, `Select`, `Checkbox`, `Switch`, `Badge` (semantic variants), `Card`, `Dialog`, `Sheet` (mobile bottom sheet for evidence & filters), `Tabs`, `Tooltip`, `Skeleton`, `Sonner` toast.
2. **Product Components:**
   - `BrandWordmark` — SVG monogram + wordmark
   - `ThemeToggle` — Light / Dark / System switch
   - `FitRing` — 44px / 56px radial score ring + semantic text label (`Apply soon`, `Good fit`, `Worth a look`)
   - `DeadlineBadge` — Icon + text + color (`Closes today`, `Closes in 2 days`, `Deadline unconfirmed`, `Rolling`)
   - `SkillChip` — Canonical name + `matched` (accent-soft), `missing` (surface-muted), `inferred` (dashed border + `Inferred` micro-tag), `removable` (edit mode)
   - `CompanyAvatar` — Deterministic monogram tile
   - `OpportunityCard` — Card anatomy per Section 15.2 (avatar, truncated title/company, location/remote, type tag, FitRing, 2-line plain-English reason, matched + missing chips, DeadlineBadge, Save/Dismiss/Applied/Apply link, source attribution when required e.g. `via Adzuna`)
   - `OpportunityDetailPane` — Score breakdown bar (`Skill overlap`, `Semantic`, `AI Fit`), reasons, red flags, eligibility, required/preferred skills, full sanitized plain-text description, sticky action bar
   - `EvidencePane` — Split desktop pane / mobile bottom sheet showing raw extracted resume text with glowing `<mark>` highlight synced to hovered/focused skill or section
   - `AppShell` — Desktop collapsible/fixed `240px` left sidebar (`Dashboard`, `Saved`, `Notifications`, `Profile`, `Settings`) + Mobile `64px` bottom tab bar (`Home`, `Saved`, `Alerts`, `Profile`) with `44px+` touch targets.

---

## 9. Voice, Tone & Microcopy Rules

- **Friendly, direct, student-grounded.** Refer to Indian compensation as `₹25,000/mo` (stipend) or `₹8–12 LPA` (salary), timezones in `IST`, and deadlines relative to today (`Closes in 2 days · 3 Dec`).
- **Actionable errors:** Never say `"An error occurred"`. Say `"We couldn't read that PDF — it looks password-protected. Upload an unlocked PDF or DOCX under 5 MB."`
- **Honest uncertainty:** If a deadline was not found or has low confidence, show `Deadline unconfirmed` with a `HelpCircle` icon — never fabricate urgency.
- **Consent & privacy transparency:** Plain English ("We extract your skills, education, and projects to match jobs. We never store DOB, gender, or government IDs. Delete everything anytime.").

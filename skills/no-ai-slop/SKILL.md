---
name: no-ai-slop
description: Use before designing or building any customer-facing screen, page, landing page, dashboard or component, and before calling UI work done. Lists the tells that make a design read as generic AI output, the combination rule that decides when they become slop, and the hierarchy/grouping/navigation rules that replace them. Triggers on - design this page, build this screen, landing page, hero section, review this UI, does this look AI-generated, make it look less generic.
---

# No AI slop

Each item below is fine on its own. The problem is **combination**: once 2–3 of
them appear on the same screen, the design reads as unedited AI output instead of
intentional work. Riyan's standard (Dec 2026).

## The tells

1. Arrow icons on every button
2. Little dots (·) between words
3. Overused eyebrows (small caps labels above every heading)
4. Cream / beige backgrounds
5. One italic word in the headline
6. Sparkle icons (✨)
7. Everything in a card
8. The word "quiet"
9. Numbered sections (01 / 02 / 03)
10. Pulsing green "live" dots
11. Blurry glows behind the hero
12. Instrument Serif
13. Colored left borders
14. Three icon cards in a row
15. Pills above the headline
16. The word "real"
17. Made-up stats
18. Two-word sentences
19. Sections fading in on scroll
20. Dithering

## The rule

- **Budget: at most one tell per screen**, and only with a reason specific to
  that screen that you can state in one sentence (e.g. "the pulsing dot marks a
  live connection the user is waiting on"). No reason → remove it.
- **Never fabricate data.** Item 17 has no budget: no invented stats, logos,
  testimonials or KPIs. Use real data or an explicit placeholder marked as one.
- Copy counts too: no "quiet", no "real", no two-word fragments as a style.
- Before handoff, run the **audit**: list every tell present on each screen.
  Two or more on a screen = not done.

## Avoiding tells is the floor, not the design

A screen with no tells and no direction is still bad: the web command center
shipped as plain tables and was rated -5/10 (Dec 2026). Every UI spec also states:
- **A direction**: a named, real reference (product or genre) and what to take from it.
- **The data made visible**: the 3-5 questions the user comes with, each answered by a
  chart, gauge, timeline or graph built on real data, not by a table to read.
- **Identity**: how the product and its actors (agents, users, repos) look and feel,
  so it is recognisable, not generic.
The user picks the direction before the build starts.
Visual design is made in Claude Design (`/design`, interactive sessions); builds port its output.

## What to do instead

**Hierarchy follows the order of operations.** Order the screen by what the user
does first, then next. The primary action of the current step is the single most
prominent thing; everything else is visibly subordinate. A user must be able to
say what to do first within 3 seconds.

**Group by relationship, not by box.** Use proximity, alignment, spacing and
type scale to group related elements. A card is for an object the user acts on
as a unit (an item in a list, a draggable thing), never a default container.
Separate groups with space before reaching for borders.

**Fold what's secondary.** Content that isn't needed for the current step goes
into accordions / disclosures / "more" (details, advanced settings, FAQs,
fine print, rarely used options). Default open only what the current step needs.
Never hide what the user needs to decide or act now.

**Simplify navigation.** Fold related items into one menu; keep top-level nav
to the few destinations users actually switch between (aim ≤ 5); move settings,
account and rare destinations into a single menu. One primary CTA in the nav at
most. No duplicate paths to the same place at the same level.

**Use the system already there.** Defer to the repo's design system, tokens and
type; don't add a display serif, glow or texture to "add personality".

**Motion only with a job** (see `motion-vocabulary`): feedback, continuity,
orientation. Not decoration, not scroll-triggered entrances by default.

## Best-practice floor (always)

- Accessible contrast (WCAG AA), visible focus, full keyboard path, real labels.
- Consistent spacing scale and a type scale of few steps; left-aligned body text.
- Clear empty, loading, error and permission states (see `ux-flow`).
- Buttons say what they do ("Save changes", not "Continue →").

## Review checklist (paste into the handoff)

- [ ] Tells present per screen: ___ (≤1, each with its reason)
- [ ] No fabricated data
- [ ] Primary action per step obvious; order matches the order of operations
- [ ] Secondary content folded; nothing needed-now is hidden
- [ ] Nav ≤ 5 top-level items, related items folded into one menu
- [ ] Cards only where the user acts on a unit

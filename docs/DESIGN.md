# Design

**Direction:** Linear's app structure, Apple's controls and materials, on near-black with floating
cards. Calm, organised and minimal: the content is the interface, and the frame recedes.

## References, and what was taken from each

| Reference | What SideDoor takes from it |
|---|---|
| Linear, "How we redesigned the Linear UI" (2024) | The "inverted L": one navigation sidebar and one header bar that control the main view. Filter and Display options live in the header, not in a permanent panel. Details sit in a side pane. Less visual noise, strict alignment, higher density without crowding. |
| Linear, "A calmer interface for a product in motion" (2026) | Navigation that recedes: a dim sidebar, muted inactive items, small icons. Structure felt through spacing and tone rather than drawn with lines. Fewer separators and softer borders. A neutral, less saturated palette. |
| Apple Human Interface Guidelines: Sidebars | Top-level areas only, at most two levels, short group labels, a sidebar people can hide, and no critical action parked at its foot. |
| Apple Human Interface Guidelines: Materials | Translucent material only for what floats above content (menus, the command menu, the profile sheet, toasts), with the page blurred behind. |
| Apple's controls | Switches for on/off settings, segmented controls for one-of-a-few choices, a sheet for the profile, the system font. |
| shadcn/ui's default dark theme | Fills carry structure instead of outlines: filled fields and buttons, a white primary button, neutral greys. |
| SideDoor's earlier black-and-white look | Separate floating cards for the list and the details, large figures, roomy rows that carry the hiring evidence in green. |

Nothing here is copied; these set the rules below.

## Rules

1. **One accent of meaning per colour.** White is the primary action and the chosen segment. Green
   is evidence of a path to a job, and a link verified open. Amber is "soon" or "check this". Red is
   failed or closing. Indigo is used only for links, "likely eligible" and a search in progress.
2. **Fills before outlines.** Cards, fields and buttons are tonal fills. Hairlines are kept for
   dividing rows and sections. Nothing has a coloured glow or a gradient.
3. **Corners are modest:** 5 px for small marks, 8 px for controls, 10 to 12 px for inner cards,
   14 px for a whole card. No pills.
4. **One typeface in three weights** (450 text, 510 medium, 590 strong), 13 px base, tight
   tracking, tabular figures. San Francisco on Apple devices, Inter elsewhere. Monospace only in
   the output log and for ids.
5. **Sentence case everywhere.** No all-caps labels, no decorative labels above headings.
6. **Motion answers an action** (a menu opening, a switch changing), 120 to 200 ms, one easing
   curve. Nothing moves to decorate. `prefers-reduced-motion` turns it off.

## Layout

| Part | What it holds |
|---|---|
| Sidebar | The app menu, search (⌘K) and "new search"; the lists (All hackathons, Get hired, Calendar, Opportunities, My hackathons, Insights); Evidence (Live activity, TinyFish usage, Prove it, How the order works); Sources with their counts or "failed"; "Powered by TinyFish"; the profile and the theme switch |
| Page header | The page's title and count, the live note while a search runs (or a warning when a source failed), then Filter, Display, Export, Run again or Stop, and the details toggle |
| List | Active filters as removable chips; six figures; column headings that sort; rows grouped by whether you can enter. A row is a status mark, the name with one fact pill, a meta line, the quoted hiring evidence, then closing date, prize, registrations and Door Strength |
| Details | A second card beside the list. Overview: actions, Save and stage, the hiring evidence with its quote, why the event is listed where it is, key facts, receipts. Prep brief: the page's own lines per section, what was not found, earlier editions |
| My hackathons | Saved events with deadline, stage, overlap warnings, tick counts, a workspace (notes, links, to-dos) and a calendar file |
| Insights | Nine cards of counts over the list; a clickable bar opens the list filtered |
| Compare | Up to three events as columns, stated facts as rows |
| Evidence pages | Full pages in place of the list, each with "Back to the list" |
| Welcome | The profile form comes first, as the bounty asks; the left column says what happens and which TinyFish products are used |

The sidebar and the details pane resize by dragging their edge (double-click resets, arrow keys
nudge) and remember their size in the browser. The list responds to its own width, not the
window's: the fact pill gives way below 820 px of list, the Registered column and half the figures
row below 760 px. Below a 1320 px window the details pane slides over the list; below 860 px the
sidebar opens over the page and closes when you choose where to go.

## Tokens and components

Tokens are at the top of `web/src/styles/app.css`: the window, one card surface, two fills, two
line weights, four text levels, the accent and three status colours. The light theme swaps tokens
and nothing else.

Components: buttons (filled, primary, quiet); the header's menus; segmented controls; switches;
scrub sliders (the filled part is the value, the label sits inside it, a native range input
underneath serves the keyboard and screen readers); tag inputs; the Door meter (five marks); filter
chips; pills.

## Keyboard

1 to 6 lists (4 is Opportunities, 5 is My hackathons, 6 is Insights), J/K or arrows rows, P profile, R rerun (Shift+R fresh), ⌘K command menu, ⌘B sidebar,
⌘J Live activity, ⌘I details, Esc closes.

## Performance

Every component subscribes to the fields it shows (`useShallow`), so a new log line or agent step
does not re-render the list. Global shortcuts read the store when a key is pressed instead of
re-binding on every change.

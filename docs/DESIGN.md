# Design

**Direction:** an edition you scroll through. One scene behind everything, each view a chapter with a
large title, and a solid sheet of facts that rises over it. Structure and motion follow
[shopify.com/editions/spring2026](https://www.shopify.com/editions/spring2026); the code, art,
words and fonts are SideDoor's own or freely licensed.

## Layout

| Part | What it is |
|---|---|
| Scene | One fixed canvas behind the page: a particle floor, columns and an open doorway. Each chapter has its own palette |
| Top bar | 50 px, clear over a title, solid once scrolled. Brand, Evidence menu, Search, TinyFish status, theme, profile (white pill button) |
| Welcome | A full-screen hero: a turning ring of one word with its reflection, an intro line, underlined links. Below, the sheet: profile form, how it works, TinyFish |
| Chapter title | `clamp(260px, 42vh, 460px)` tall, shorter than the reference so the list starts above the fold. Title, count, one line of explanation |
| Toolbar | 56 px, sticks under the top bar and takes over the chapter's name; holds the view's actions |
| Chapter sheet | Solid background on a 1200 px measure: large figures, hairline rules, underlined names, grey notes |
| Section pill | White, bottom centre, names the current chapter and opens upward to switch. Hidden on the welcome hero and on phones |
| Index | A drawer from the left: views with counts, evidence pages, sources, profile. Resizable |
| Details | A panel that slides in from the right. Beside the list from 1320 px, over it below that, full width on a phone |

The list responds to its own width (container queries at 900, 760 and 560 px). At 760 px of window
the pill gives way to the menu button and the index fills the screen.

## Type and colour

- Display: Schibsted Grotesk, weight 400. Chapter titles up to 120 px at -0.06em and 0.96 line height.
- Text: Inter, falling back to the system font; tabular figures for counts and dates.
- Near-black `#090909` with white, and a light theme that swaps tokens.
- Colour in the interface means something: green is a path to a job or a link verified open, amber
  is "soon" or "check this", red is failed or closing, indigo is links, "likely eligible" and work in
  progress. The scene's palettes are decoration and carry no meaning.
- Radii come from the `--r-*` tokens; round buttons and the pill are deliberate.

## Motion

Easings: `--ease` `cubic-bezier(.4,0,.2,1)` for colour and opacity, `--out` `cubic-bezier(.16,1,.3,1)`
for things that move, `--drawer` `cubic-bezier(.32,.72,0,1)` for the pill opening.

| Motion | Behaviour |
|---|---|
| Ring | One turn in 26 s; lifts, grows and fades as you scroll |
| Chapter title | Enters from 28 px below over 0.7 s; then scrolls slower than the page and fades |
| Sheet | Scrolls up over the fixed scene |
| Scene | Drifts, leans toward the pointer, walks toward the door as you scroll, and streaks on a chapter change |
| Pill | Slides up after the hero (0.36 s); rows open in 0.24 s; the label types in letter by letter |
| Index, details | Slide in over 0.36 s |
| Search | The command menu unfolds from the bar |
| Sections and cards | Rise in once as they enter the view |

`prefers-reduced-motion` stops the ring, parallax and slides, and the scene draws one still frame.

## Keyboard

1 to 6 views (4 is Opportunities, 5 is My hackathons, 6 is Insights), J/K or arrows rows, P profile,
R rerun (Shift+R fresh), ⌘K search, ⌘B index, ⌘J Live activity, ⌘I details, Esc closes.

## Performance

The scene is a 2D canvas capped at 30 frames a second, and stops when it is scrolled out of sight or
the tab is hidden. Components subscribe only to the fields they show (`useShallow`).

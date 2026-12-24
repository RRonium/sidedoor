# Design

**Direction:** an edition you scroll through. One 3D scene runs behind the whole page, each view is a
chapter that opens on a large title standing in its own place, and the facts sit over the same place
gone quiet. Structure and motion follow
[shopify.com/editions/spring2026](https://www.shopify.com/editions/spring2026); the code, art,
words and fonts are SideDoor's own or freely licensed.

## Layout

| Part | What it is |
|---|---|
| Scene | One fixed canvas behind the page (`web/src/scene`). Every chapter has its own place, made of points |
| Top bar | 50 px, clear over a title, tinted glass over text. Brand, Evidence menu, Search, TinyFish status, theme, profile (white pill button) |
| Welcome | The hero is 160% of the window tall: a door ajar, seen from above on the right, a student walking to it, a desk with a lit screen and a briefcase, and one word turning well clear above the door. Then three chapters: Your profile, How it works, TinyFish |
| Chapter title | Up to 120 px, one line of explanation. A full window on the welcome page; `clamp(340px, 62svh, 680px)` in the app, shorter than the reference so the list starts above the fold |
| Toolbar | 56 px, sticks under the top bar and takes over the chapter's name; holds the view's actions |
| Text | On a 1200 px measure over the quiet scene: large figures, hairline rules, underlined names, see-through fills. There is no solid sheet |
| Next chapter | At the foot of every view the next chapter's place rises, with its title as a button |
| Section pill | White, bottom centre, names the current chapter and opens upward to switch. Hidden until you scroll the welcome hero, and on phones. Where text passes beneath, a 62 px strip of tinted glass carries it, so no row or button is half covered; a message takes the pill's place for a moment. It comes before the page in tab order |
| Index | A drawer from the left: views with counts, evidence pages, sources, profile. Resizable. Any choice closes it |
| Details | A panel that slides in from the right. Beside the list from 1320 px, over it below that (Esc closes it), full width on a phone |

The list responds to its own width (container queries at 900, 760 and 560 px). At 760 px of window
the pill gives way to the menu button and the index fills the screen. The phone calendar counts each
day in the grid and names the events in a list below it.

## The scene

| File | What it does |
|---|---|
| `scene/worlds.ts` | The twelve places: points on boxes, tubes and rounds, lit by one lamp, from a fixed seed; each place's colours and camera |
| `scene/build.worker.ts` | Works those points out off the main thread |
| `scene/shaders.ts` | The air (cloud, light, shafts), the points, the word on its ring, and the pass that joins two places |
| `scene/engine.ts` | Reads the page each frame and draws it. WebGL 2, no library |

The page says what is where with three attributes: `data-scene="<place>"` (from here down, this
place), `data-calm` (from here down, text) and `data-shade` (a title or text over the open scene).

**Contrast is part of the scene.** Behind text the picture sinks into the chapter's deep colour and its
luminance is held at 0.019 or below (0.80 or above on paper); behind titles at 0.15 (0.42). The text
tokens are chosen against those limits with every fill on top, and all reach 4.5:1. If you change a
limit, a fill or a text token, check them together.

The places are decoration. None of them stands for data, so never draw something that could be read
as a count or a chart. There is no video, audio or image file.

## Type and colour

- Display: Schibsted Grotesk, weight 400. Chapter titles up to 120 px at -0.065em and 0.96 line height.
- Text: Inter, falling back to the system font; tabular figures for counts and dates.
- Each chapter has one deep colour (a pale one in the light theme). Bars, panels and menus are tinted
  with it through `--deep`; there is no flat black.
- Colour in the interface means something: green is a path to a job or a link verified open, amber
  is "soon" or "check this", red is failed or closing, indigo is links, "likely eligible" and work in
  progress. The scene's palettes are decoration and carry no meaning.
- Radii come from the `--r-*` tokens; round buttons and the pill are deliberate.

## Motion

Easings: `--ease` `cubic-bezier(.4,0,.2,1)` for colour and opacity, `--enter`
`cubic-bezier(.215,.61,.355,1)` for things that enter, `--out` `cubic-bezier(.16,1,.3,1)` for panels,
`--drawer` `cubic-bezier(.32,.72,0,1)` for the pill opening.

| Motion | Behaviour |
|---|---|
| Arrival | The points gather from one small cluster into the place over 2.1 s, then the word fades in |
| Word | One turn in 26 s, inside the scene, so the edge between chapters bends it too |
| Walk | Scrolling moves the camera in; on the welcome page it also opens the door |
| Between chapters | A liquid edge rises with the page. The leaving place is drawn into it; the arriving one streaks from the middle until it settles |
| Changing view | The same edge sweeps up once, 1.25 s, unless you came through the next-chapter title |
| Pointer | The camera leans and nearby points part |
| Hero lines | Fade in 0.3 s as soon as you scroll, and the pill takes their place |
| Cards and columns | Enter once, 12 px from the left, 0.5 s fade and 1 s move, 0.1 s apart (`lib/motion.ts`) |
| Pill | Slides up in 0.36 s; rows follow each other from the bottom; the label types in letter by letter |
| Index, details | Slide in over 0.36 s |
| Search | The command menu unfolds from the bar |

`prefers-reduced-motion` draws the scene as a still, repainted only when the page scrolls: no walk,
bend, streaks, sweeps or slides, and links jump instead of gliding.

## Keyboard

1 to 6 views (4 is Opportunities, 5 is My hackathons, 6 is Insights), J/K or arrows rows, P profile,
R rerun (Shift+R fresh), ⌘K search, ⌘B index, ⌘J Live activity, ⌘I details. Esc closes the
topmost layer and gives the focus back; while a layer is open the page beneath takes no focus.

## Performance

180,000 points on a computer, 70,000 on a phone, 12 bytes each. The canvas draws at up to 1.5 pixels per
CSS pixel (1.75 on a phone). It carries fewer points behind text, and draws nothing at all while text fills a resting window, while the
profile, search or index lies over the page, or while the tab is hidden; scrolling wakes it. If
frames arrive late it lowers its resolution and then its points, and climbs back a step at a time
once frames are on time. Without WebGL 2 the page keeps the chapter's plain colour and the hero is
only as tall as its words.

Measured on an M4 at 1470 by 800, 2x: median 16.7 ms and worst 17.8 ms a frame while scrolling the
welcome page and a 42-row list. Components subscribe only to the fields they show (`useShallow`).

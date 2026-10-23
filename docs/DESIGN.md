# Design: neo-brutalist bench equipment

The web UI looks like a tidy electronics bench: black ink on white, flat
saturated fills, hard offset shadows, and the vocabulary of hardware that
students already handle in the lab: hookup wire, LEDs, asset tags,
datasheet tables, breadboards. The only loud element is the live chart on the
device page, styled like a strip-chart recorder.

## Principles

1. **Ink, not haze.** Every card, input, button and table has a 3 px pure
   black (`#000`) outline and a hard offset shadow with zero blur. No
   gradients, no blurred shadows, no translucent glass, no hairline borders.
2. **Spend boldness once.** The strip chart gets the heavy treatment (gridded
   paper, sprocket holes, thick ink trace, pen at the right edge).
   Everything else stays quiet: white surfaces, black text, one yellow
   action colour.
3. **Speak hardware.** Protocol badges are coloured like wire insulation.
   Device status is an LED plus a word. Device entries read like equipment
   asset tags. Data sits in datasheet tables. Empty states sit on a
   breadboard hole grid.
4. **Never colour alone.** Every status has a word next to its colour; every
   badge carries its protocol name. All text is black on a fill, so contrast
   never depends on the fill.
5. **Motion means something happened.** Buttons press into their shadow
   when you hover or press them; a value flashes when a new reading arrives;
   the chart scrolls when data comes in. Nothing moves on its own, and
   `prefers-reduced-motion` turns all of it off.
6. **Plain, active copy.** "Register device", "Rotate key", "Send the first
   reading". Errors say what went wrong and how to fix it.

## Palette

Six named colours. Every one is a CSS custom property in
`static/css/app.css`; no other colours appear in the UI.

| Token | Hex | Role |
|---|---|---|
| `--ink` | `#000000` | Outlines, text, hard shadows, the chart's ink trace, an unlit LED |
| `--paper` | `#FFFFFF` | Cards, inputs, tables, chart paper |
| `--board` | `#ECEFF3` | Page ground (cool grey, like a breadboard's plastic) |
| `--wire-yellow` | `#FFD23F` | The single action colour (primary buttons), the HTTP wire badge, the new-reading flash, warning notices |
| `--wire-blue` | `#4D8DFF` | The MQTT wire badge |
| `--led-green` | `#2BD46F` | A lit "online" LED, the grid lines of the chart paper |

Contrast (WCAG 2.1, measured):

| Pair | Ratio | Use |
|---|---|---|
| ink on paper | 21.0:1 | body text |
| ink on board | 18.2:1 | text on the page ground |
| ink on wire-yellow | 14.5:1 | button labels, HTTP badge |
| ink on led-green | 10.8:1 | (LED has a word beside it) |
| ink on wire-blue | 6.6:1 | MQTT badge |

Rules that follow from the numbers: colour fills (yellow, blue, green) are
pale against white (1.4–3.2:1), so a fill **always** carries the black
outline; text is **always** ink. The focus ring is ink with an offset gap,
because blue on the board ground would only reach 2.8:1.

## Type

Two families, clearly distinct:

- **Archivo** (variable, self-hosted from `static/fonts/`, OFL licence). Its
  width axis gives two cuts from one file:
  - *Archivo Expanded Heavy* (`wdth 125`, `wght 800`) for headings, device
    names and big readouts.
  - *Archivo* (`wdth 100`, `wght 400/600`) for body text, labels and tables.
- **System monospace** (`ui-monospace, SF Mono, Menlo, Consolas, Liberation
  Mono`) only for real code: commands, API keys, device IDs, JSON.

Sensor values, times and counts use tabular figures
(`font-variant-numeric: tabular-nums`) so columns of numbers line up.
Sentence case everywhere; no all-caps labels and no eyebrow labels above
headings.

| Role | Size / line height | Cut |
|---|---|---|
| Page title (h1) | 2rem / 1.1 (1.625rem on phones) | Expanded 800 |
| Section title (h2) | 1.375rem / 1.2 | Expanded 800 |
| Card title (h3, device name) | 1.125rem / 1.25 | Expanded 750 |
| Readout (latest value) | 1.5rem / 1.1 | Normal 700, tabular |
| Body | 1rem / 1.5 | Normal 400 |
| Small (meta, table headers) | 0.875rem / 1.4 | Normal 600 |
| Code | 0.875rem / 1.5 | Monospace |

## Components

- **Button**: 3 px ink outline, 4 px hard shadow, no radius. Primary =
  yellow fill; secondary = paper fill; destructive = ink fill with paper
  text. Hover moves it 2 px into its shadow, active moves it all the way
  (shadow 0). Labels are verbs, no trailing arrows.
- **Wire badge** (`HTTP`, `MQTT`): a pill like a piece of insulated wire,
  2 px ink outline, yellow (HTTP) or blue (MQTT) fill, the protocol name in
  600 weight.
- **LED status**: a 0.75 rem circle with a 2 px ink outline, followed by the
  word. Online = lit green; offline = unlit (ink); never seen = empty socket
  (paper fill). The word carries the meaning; the LED adds the glance.
- **Asset tag** (device card on the dashboard): a white label with ink
  outline and shadow, split by 3 px rules into a header (LED + status, last
  protocol badge), the name block (name, location, ID in monospace), a
  datasheet of latest values, and a footer (last seen, message count).
- **Datasheet table**: ink outer frame, 3 px rule under the header row, 1.5 px
  ink row rules, right-aligned tabular numbers, a "Unit" column.
- **Code block**: paper fill, ink outline, monospace, horizontal scroll inside
  the block, a "Copy" button.
- **Notice**: messages after an action. Success = paper with ink outline;
  warning or error = yellow fill with ink outline and text that says how to
  fix it.
- **Empty state**: a panel on a breadboard grid (rows of small holes), with
  numbered steps that tell you exactly what to do next.

## The strip chart (device page)

The one loud element. It imitates a paper strip-chart recorder:

- A thick ink bezel (6 px shadow instead of 4 px) around white chart paper.
- Paper ruled with led-green grid lines; time runs left to right.
- A row of sprocket holes along the top and bottom edge of the paper.
- A 3 px ink trace with no smoothing and no fill; the newest reading is the
  pen, a square ink marker at the right edge.
- Controls above the paper: a metric selector and a 1 h / 24 h / 7 d
  segmented switch (the active segment is pressed in and yellow).
- Every 5 seconds the page polls the latest-readings endpoint; a new value
  for the selected metric is added at the right edge and the window scrolls
  left. With reduced motion the chart redraws without animation.
- Time is plotted on a linear axis of epoch milliseconds; tick labels are
  formatted in UTC by our own code ("14:05", or "Oct 23 14:00" for 7 days).

## Wireframes

Dashboard (desktop; on phones the tags stack in one column):

```
+--------------------------------------------------------------------------+
| IoT platform                               alice   [Log out]             |
+==========================================================================+
|                                                                          |
| Devices                                              [Register device]   |
| 2 devices, 1 online. Data arrives over HTTP and MQTT.                    |
|                                                                          |
| +--------------------------------+  +--------------------------------+   |
| | (●) Online             (MQTT)  |  | ( ) Never seen                 |   |
| |================================|  |================================|   |
| | Greenhouse sensor              |  | Boiler room                    |   |
| | Greenhouse 2                   |  | Basement                       |   |
| | 6808b4d3-ba2e-43b5-9d46-7d8…   |  | 1d0e4c2a-77f1-4c55-8f0b-2a3…   |   |
| |================================|  |================================|   |
| | temperature          22.4 °C   |  | No data yet. Open the device   |   |
| | humidity             41.0 %    |  | to see how to send the first   |   |
| |--------------------------------|  | reading.                       |   |
| | Last seen 12 seconds ago       |  |--------------------------------|   |
| | 1,204 messages                 |  | Registered Oct 23, 2026        |   |
| +--------------------------------+  +--------------------------------+   |
|                                                                          |
+--------------------------------------------------------------------------+
```

Device page (desktop; on phones every block is full width, in this order):

```
+--------------------------------------------------------------------------+
| IoT platform                               alice   [Log out]             |
+==========================================================================+
| All devices                                                              |
| Greenhouse sensor                                         (●) Online     |
| Greenhouse 2                                                             |
| [Edit] [Rotate key] [Deactivate]                              [Delete]   |
|                                                                          |
| Latest readings                                                          |
| +----------------+------------+------+------------------------------+    |
| | Metric         |      Value | Unit | Measured (UTC)               |    |
| |================+============+======+==============================|    |
| | humidity       |       41.0 | %    | 2026-10-23 14:05:00          |    |
| | temperature    |       22.4 | °C   | 2026-10-23 14:05:00          |    |
| +----------------+------------+------+------------------------------+    |
|                                                                          |
| Live chart                                                               |
| ##########################################################################
| # Metric [temperature v]          [ 1 h ][24 h][ 7 d ]       22.4 °C    #
| #  o   o   o   o   o   o   o   o   o   o   o   o   o   o   o   o   o    #
| #  |    :    |    :    |    :    |    :    |    :    |    :    |  __▪   #
| #  |    :    |    :    |    :    |    :  __|_   :    |    : ___|_/      #
| #  |----:----|----:----|----:--__|_/  :    | \__:____|___/    |        #
| #  |    :    |    :    |  __/    |    :    |    :    |    :    |        #
| #  o   o   o   o   o   o   o   o   o   o   o   o   o   o   o   o   o    #
| #  13:10     13:20     13:30     13:40     13:50     14:00     (UTC)    #
| ##########################################################################
|                                                                          |
| Recent messages                                                          |
| +---------------------+----------+---------------------+---------------+ |
| | Received (UTC)      | Protocol | Device time (UTC)   | Readings      | |
| |=====================+==========+=====================+===============| |
| | 2026-10-23 14:05:02 |  (MQTT)  | 2026-10-23 14:05:00 | temperature … | |
| | 2026-10-23 14:04:57 |  (HTTP)  | –                   | temperature … | |
| +---------------------+----------+---------------------+---------------+ |
|                                                                          |
| Device details                                                           |
| ID 6808b4d3-…  API key dk_3DmlqW…  Registered …  Description …           |
+--------------------------------------------------------------------------+
```

## Checked against the brief

Before writing CSS this document was reviewed against the brief. These are
the ideas that were tried and revised along the way:

- **MQTT badge colour.** Green wire was the first pick, but green is also the
  "online" LED, so a green badge next to a green LED would blur two meanings.
  MQTT is blue wire instead; green belongs only to the LED and chart paper.
- **A red danger colour** would have made seven colours. It was dropped: the
  delete button is solid ink, which is the loudest thing in a black-and-white
  UI anyway, and it always leads to a confirmation page.
- **Blue focus ring.** Ruled out by the contrast numbers above (2.8:1 on the
  board ground); focus is a thick ink outline with an offset gap.
- **LED on a black tag header.** It looked like a real front panel, but an
  unlit (offline) LED would vanish on black. The tag header is white.
- **Breadboard power rails** (red and blue stripes under the page header) and
  **a breadboard hole grid as the page background** were both cut to keep
  the pages quiet. The hole grid survives only behind empty states, where an
  instruction panel benefits from being noticed.
- **Page ground.** Pure white made cards hard to separate; the ground is a
  cool grey, deliberately not cream, with black-outlined white cards on it.
- **Copy and labels**, checked against the list of generated-UI tells: no
  arrows in button text, no "A · B · C" meta strings, no all-caps or eyebrow
  labels, sentence case throughout.

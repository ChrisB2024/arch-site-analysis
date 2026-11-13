# Brief-guided site analysis: the framework

Status: **draft for Chris's review.** Not part of the spec, not tied to any phase.

Source: Prof. Welty's slides on Edward T. White, *Site Analysis* (`~/Downloads/Site Analysis.pdf`, 49 slides). Nothing else was used. We take the method and the categories; we never reproduce the book's figures or text.

## 1. The idea in one paragraph

**It works like a chatbot for site analysis: put the brief in, get a rough result back, then tweak it.** (Chris, 2026-11-11: input must be as easy as possible.)

The student gives the tool their brief and their site. In about a minute they get a rough board: the **influence wheel** (which site influences matter most for this project, and why) and a first diagram for each influence, drawn from data. Nothing else is required to get that far.

From there, everything is a tweak. The student talks to the board ("noise matters more than views", "that corner isn't quiet, there's a bus stop"), or answers the tool's next question, or drops in a photo of a sketch. Each tweak visibly changes the board. The carousel is the tool's queue of next-best questions, one at a time, all skippable.

The wheel is the guardrail: the software only asks about, and draws, what is on it.

The starting weights come from the site itself, so the rough board is specific to the place before the student has said anything. Two students on the same site start from the same rough board. Every tweak moves theirs away from it: their position, their ranking, their observations, their sketches. The board shows how far it has moved (§3).

## 2. What the slides give us

| From the slides | What we build from it |
|---|---|
| **Site as active network**, not an inert plot | Every prompt asks about a force acting on the site (movement, noise, sun, views, people), never a bare inventory |
| **Consequence triangle**: users, building, context | The centre of the wheel. The student names the users and says which corner leads |
| **Eleven influences**: location, neighborhood context, size and zoning, legal, natural physical features, man-made features, circulation, utilities, sensory, human and cultural, climate | The eleven segments of the wheel and the content of the carousel cards |
| **Zoom order**: city in region → neighborhood in city → site in neighborhood → on the site | The order of the cards |
| **Annotated diagrams**: every example carries distances, times of day, durations, counts, +/− judgments, "future" notes | The six prompt types in §6 |
| **Rough numbers on drawings**: "250′ × 220′", "55,000 sf", "68 dB", "1500 vehicles per day", "8–9 AM, 5–7 PM" | Sketches carry rough dimensions and times (§7) |
| **Initial diagram → refined diagram**: simpler shapes, one arrowhead family, line-weight hierarchy, fewer tones, careful tone placement, same base drawing and border | The self-critique checklist on every sketch (§7) |
| **Site conditions → design response vignettes → site-use alternatives** | The last card. Conditions and responses are kept apart (§5, card 11) |

## 3. The flow

```
IN (one step)            OUT (about a minute)            TWEAK (as much or as little as they like)
brief + site      →      rough board:              →     chat · next question · sketch photo
(+ optional: one-line    wheel + a data diagram           each one updates the board
 angle, photos)          per influence + gaps
```

**In.** Paste or upload the brief; type an address or outline the site. Optional and skippable: one line on their angle, any photos or sketches they already have.

**Out.** The rough board is built with no further questions:
- the brief card (card 0), filled in by the tool
- the wheel (card 2), with default weights taken from the site
- cards 3–10, each with its data diagram and a draft finding, tagged **data**
- on each card, the gaps only the student can fill, tagged **unknown** ("what is this corner like at 5 pm?")

**Tweak.** Three ways, all equal:

| Way | Example |
|---|---|
| Say it | "make circulation core" · "the lot behind is a parking lot, not vacant" · "I care about kids walking from the school" |
| Answer the next question | the carousel offers one question at a time, the most valuable gap first; skip is always there |
| Drop something in | a sketch photo, a site photo, a voice note |

The tool works out which card a tweak belongs to; the student never has to file it.

**How much is yours.** The board carries a simple meter: how many findings are still the tool's draft and how many the student has confirmed, changed or added. A board that is all draft is a starting point, and it says so.

The cards below are the structure behind the board. The student can walk them in order, but never has to.

The gather cards have two passes:
- **Desk pass**, before the site visit: what data and the brief can answer. Each card ends by adding lines to a printable **field sheet**.
- **Field pass**, on or after the visit: observations and sketches.

Anything only a visit can answer stays empty until the student fills it. The tool never guesses it.

## 4. Frame: cards 0–2

### Card 0: Brief

The student pastes or uploads the brief. The tool extracts a **brief card** and the student corrects it. Every field shows the phrase of the brief it came from; a field with no supporting phrase is left blank and asked.

| Field | Example |
|---|---|
| Program | neighborhood library with a childcare room, 12,000 sf |
| Users named | children, parents, commuters |
| Site | corner lot, two blocks from the train station |
| Themes the brief stresses | "civic presence", "daylight" |
| Hard constraints | max 3 stories, keep the two street trees |
| Required deliverables | site analysis board, 1/16″ site model |
| Not stated | parking, budget, hours |

If there is no brief, or it is three lines long, the same fields are asked as questions.

### Card 1: Your read

Optional at the start (one line is enough, or skip). The tool comes back to it as its first questions once the rough board is up, because it changes the board more than anything else.

1. **Position:** "This project is about ___ for ___ because ___."
2. **Triangle:** name the users (the slide's list is a start: owners, workers, customers, neighbors, passers-by). Which corner leads for you: users, building or context?
3. **Tension:** two things the brief asks for that pull against each other.
4. **Not about:** one thing you will deliberately not chase.
5. **First sketch:** from memory or from the map, draw the site the way you understand it right now. Wrong is fine. It is kept and shown next to the final composite.

### Card 2: The wheel

```
                   Location
          Climate            Neighborhood
     Human &                       Size & zoning
     cultural      users
                   /    \            Legal
     Sensory   bldg ─── context
                                   Natural features
          Utilities          Man-made
                  Circulation
```

Each segment gets a weight, and each weight shows its reason: a fact about the site, a quoted brief phrase, a line from the student's read, or "baseline".

| Weight | Limit | What it buys |
|---|---|---|
| **Core** | at most 3 | full card: 4–5 prompts, sketch expected |
| **Supporting** | at most 4 | short card: 2 prompts, sketch optional |
| **Baseline** | the rest | data filled in automatically, one confirm-or-correct prompt |

- **Default weights come from the site** (Chris, 2026-11-11). The rough board starts from what the site's own data says is strongest there, so it appears at once and is already specific to that place:

  | The site's data shows | Default pushes up |
  |---|---|
  | an arterial road or rail line on the boundary | circulation, sensory (noise) |
  | steep slope, or inside a flood zone | natural features |
  | inside or beside a historic district or landmark | neighborhood context |
  | a transit station within a short walk | location, circulation |
  | an irregular or tightly zoned lot | size and zoning |
  | long open sightlines, or a tall neighbor to the south | sensory (views), climate |

  Each default shows the site fact behind it ("core because Broad St carries the heaviest traffic on your boundary").
- **The student sets the weights from there.** They change them by saying so or dragging, and the tool asks once to confirm ("Core is now noise, people, trees. Right?"). The brief and the student's position are the reasons to move away from the site default. The limits force a ranking, and the ranking is the student's argument.
- **No segment can be removed.** A proper analysis touches all eleven. Size and zoning, legal, circulation and climate can never go below baseline with data, however the student ranks them.
- Each segment also shows its **fill**: empty, data, observed, sketched. The wheel doubles as the progress bar.

**Same brief, two students:**

| | Student A | Student B |
|---|---|---|
| Position | "a threshold that catches commuters on the way home" | "a quiet room for children in a loud part of the city" |
| Leads | context | users |
| Core | circulation, location, sensory (views into the site) | sensory (noise), human and cultural, natural features |
| Movement card asks | "Stand at the corner from 5 to 6 pm. Sketch where people leaving the station walk and where they cut the corner. Pace the sidewalk at its narrowest." | "Mark the one street crossing a child walking from the nearest school has to make." |

## 5. Gather and synthesize: cards 3–11

Cards follow the slides' zoom order. Core cards expand, baseline cards collapse to one line.

| # | Card | Influences | The slides' diagrams it covers | Sketch that fits |
|---|---|---|---|---|
| 3 | **Locate** | location | city in region; neighborhood in city; site in neighborhood; distances and travel times to related places | none needed; the student **picks the related places** for their program |
| 4 | **Surroundings** | neighborhood context | zoning; existing and projected uses; use of exterior space; solid–void; architectural patterns; significant buildings | street elevation with floor counts and bay widths |
| 5 | **Limits** | size and zoning, legal | lot dimensions and area, setbacks, easements, buildable area; jurisdiction, ownership, future plans | dimensioned lot plan |
| 6 | **Ground** | natural features, man-made features, utilities | contours, high and low points, drainage, vegetation; walls, curb cuts, poles, paving | site section with rough heights |
| 7 | **Movement** | circulation | vehicular and pedestrian patterns around and on the site; peaks, bus stops, shortcuts, service access | paths over the base, with times |
| 8 | **Senses** | sensory | views into, from and through the site; view quality by position; points of interest; noise | view cones with +/−; noise sources with time and duration |
| 9 | **People** | human and cultural | who lives and works nearby; activities and events; negative activity; attitudes | activity map: who, where, when |
| 10 | **Climate** | climate | sun path and angles, wind by season, rain; the critical conditions, not just the averages | section with sun angle on the student's chosen spot |
| 11 | **Composite** | all | conditions → design response vignettes → site-use alternatives | the student's own |

Every card has the same five parts:
1. **Why this, for you:** one line tying the influence to a brief phrase or to the student's position.
2. **What the data already says:** shown as a diagram, marked as data.
3. **Prompts:** see §6.
4. **Give:** text box, sketch slot, photo slot.
5. **Done when:** a visible finish line, e.g. "two paths drawn, one time of day noted, one judgment made".

**Card 11** has three steps, and the tool's role shrinks at each one:
1. **Rank:** the student picks the five conditions that matter most and marks where two of them conflict (the best view faces the loudest street). The tool lays the chosen diagrams over one base.
2. **Respond:** the slides' two-row sheet. The tool fills the top row (site conditions) from the cards. The bottom row (design response vignettes) is blank frames on the same base. The student draws them.
3. **Alternatives:** blank site-use frames. The student's work only.

## 6. Prompts

Every annotation in the slides' example diagrams is one of six kinds. Every prompt the tool writes is one of the same six.

| Type | Asks | Example in the slides |
|---|---|---|
| **Locate** | where is it | "bus stop", "stop sign", "40″ live oak" |
| **Measure** | how much | "250′", "1500 vehicles per day", "68 dB" |
| **Time** | when, how long, how often | "8–9 AM, 5–7 PM", "Sundays only", "duration: 15 minutes" |
| **Judge** | how good, ranked how | +/− on views; positions ranked 1–6; arrow width = importance |
| **Project** | what will change | "future heavy pulse from apartments" |
| **Ask** | what do people think | "neighborhood values the woods" |

**Shape of a prompt:** action + place + time → what to record → how to hand it back → why (the quoted reason).

> *Stand across the street at the hour the childcare room would let out. Count the people who pass the corner in ten minutes and note which way they go. Draw the paths over the base and write the count next to each. (Why: your position says "catches commuters on the way home".)*

**Guardrail rules:**
1. A prompt must name a wheel segment **and** quote a reason. No reason, no prompt.
2. The count of prompts per card is set by the segment's weight, not by how much the model has to say.
3. Prompts ask about **conditions**. Nothing before card 11 asks what the building should do.
4. Anything interesting but off the wheel goes to a **parked list** the student can open later. It never becomes a card on its own.
5. "I don't know yet" is a valid answer. It becomes a line on the field sheet.

## 6a. Getting the best possible answer

The tool is free to interpret, propose and push back. Its job on every card is to turn a loose answer into a specific one.

**Each prompt type has its own input, so the answer arrives structured:**

| Type | Input |
|---|---|
| Locate | pin, line or area dropped on the base map |
| Measure | number + unit + method (paced, counted, compared, measured) |
| Time | day-of-week and hour picker, duration, "how often" |
| Judge | +/− slider or rank order, plus one line of why |
| Project | what changes, when, how sure (certain / likely / rumor) |
| Ask | who said it (role, not name), their words, how many people agreed |

A free-text box and a sketch slot sit under every one of them.

**The specificity check.** Before an answer is accepted, the tool looks for a place, a number and a time. For each one missing, it asks one follow-up:

> "Busy street" → *Busy with what: cars, buses, people? Roughly how many pass in a minute? At what hour did you see it?*

One follow-up per gap, two at most (Chris, 2026-11-11), then it moves on. The student can always answer "didn't notice", which goes on the field sheet.

**The tool's reading and the student's, side by side.** The rough board is the tool's reading. Once the student gives a position, the tool marks where the two differ. Each difference becomes a question: *"The brief says 'civic presence' four times and your position doesn't mention it. Deliberate?"* A deliberate "yes" is the student's angle, and it is recorded as such.

**The tool challenges across cards.** When two answers disagree (the quiet corner on card 8 is the bus stop on card 7), it shows both and asks which holds, or whether the conflict is the finding.

**The tool suggests where to look.** From the data, it proposes vantage points, times to visit and things worth checking ("the parcel behind yours changed owner this year"). The student accepts or dismisses each; only accepted ones become prompts.

**Field capture on a phone.** The field sheet is also a phone view: one prompt per screen, GPS pin, photo, voice note transcribed to text, and a camera shortcut for a paper sketch. Everything is time-stamped automatically, so "observed" evidence carries its date and hour without the student typing it.

**Examples, not blanks.** Every sketch slot shows a small example of the diagram type being asked for (our own drawings), and a faint site base to draw over.

## 7. Sketches

Sketching is encouraged on every card, expected on core cards, and never blocks progress.

**How a sketch gets in:** drawn on screen over the site base, or drawn on paper (ideally over a printed base) and photographed.

**What makes it usable:** a north arrow, at least two rough dimensions, one label with a time or date.

**Rough dimensions without a tape:**

| Method | How |
|---|---|
| Pace | calibrate once against a known length, then count steps |
| Count | floors, window bays, parking stalls, paving joints |
| Compare | to a car, a door, a person |
| Body | arm span; eye height for where a view opens or closes |

Each number is stored with its method and a `~`, e.g. `~42 ft, paced`. Estimates are never shown as measurements.

**What the tool does with a sketch:**
- **Pins it** to the base: the student clicks two points they can identify on both.
- **Reads the numbers and labels**, and the student confirms each one. If it can't read them, the student types them in.
- **Checks them against the data** and asks when they disagree: "You paced the sidewalk at ~14 ft; parcel data implies 10 ft. Which is right, and what is in the difference?" The gap is often the finding (a planting strip, a stoop, a fence).
- **Keeps the drawing as drawn.** It appears on the board next to the data diagram for the same influence. The tool never redraws or cleans up the student's hand.

**Self-critique instead of auto-fix.** After upload, the card shows the slides' refinement checklist for the student to apply themselves:
- shapes simplified
- one arrowhead family
- line weights in a hierarchy
- few tones, placed where they carry meaning
- same base and border as the other diagrams
- sized to its importance

## 8. Evidence rules

Every piece of content carries one of four tags, visible on screen and on the board:

| Tag | Meaning |
|---|---|
| **Data** | from a named source |
| **Observed** | the student saw, counted or measured it; has a date and time |
| **Judged** | the student's rating or reading |
| **Unknown** | asked, not yet answered |

The tool may propose, interpret and challenge (§6a), and anything it proposes is tagged as a suggestion until the student accepts it. It never records an observation the student didn't make.

## 9. Output

One board, in this order:
1. Brief card and the student's position.
2. The wheel, with weights and reasons.
3. One row per influence, core first: data diagram | student's sketch | three-line finding.
4. Composite, with the conflicts marked.
5. Conditions → response sheet.
6. First sketch from card 1 beside the composite: how the reading changed.
7. Evidence log: what came from data, what the student observed, and when.

## 10. Holes, and how the framework closes them

| Hole | Answer |
|---|---|
| Brief is missing, vague, or names no site | Card 0 falls back to questions; blank fields stay blank |
| Tool's summary overwrites the student's own thinking | Card 1 is written before any interpretation is shown |
| Student narrows too far and misses something a jury will ask about | No segment can be removed; four have a data floor |
| Tool wanders into every dataset it has | Fixed budget per weight; a prompt needs a quoted reason; parked list |
| Tool invents site facts | Four evidence tags; only "data" can come from the tool; field-only items stay empty |
| Student hasn't visited the site yet | Desk pass builds the field sheet; field pass fills it |
| Sketch is unreadable to the software | Student types the numbers; the image is still kept and shown |
| Student's reading changes midway | Wheel is versioned; re-weighting re-orders cards but keeps the evidence |
| Same brief, same output across a studio | Position, forced ranking, self-chosen related places and vantage points, timed observations, hand sketches. Nothing is shared between students |
| Group projects | One shared brief card; each member writes their own read, and the group sets one wheel from them |
| Looks like the tool did the student's work | Evidence log on the board shows who supplied what |
| "People" and "negative activity" can stigmatize or expose | Area-level patterns only; no photos of identifiable people; interview notes stay anonymous |
| Not enough time | Quick mode: core cards only plus the four floors; save and resume anywhere |
| Units and scale drift between sketches | One unit per project; every sketch is pinned to the same base |

## 11. Decisions for Chris

All answered by Chris, 2026-11-11.

| # | Question | Decision |
|---|---|---|
| 1 | Who sets the wheel's weights? | defaults come from the site; the student changes them and the tool asks to confirm |
| 2 | Does card 11 live in the product? | yes, with blank response frames |
| 3 | Sketch input for a first version | photo upload only |
| 4 | Core / supporting limits | 3 / 4 (left at the recommendation; tune with real students) |
| 5 | Follow-up cap | 2 per answer |
| 6 | Does the tool draft design-response vignettes? | no, blank frames |
| 7 | Interaction model | chatbot-style: brief in, rough board out, tweak after. Nothing is required before the first result |

Assumed, not asked: a language model reads the brief, writes the prompts and follow-ups, and reads sketch labels.

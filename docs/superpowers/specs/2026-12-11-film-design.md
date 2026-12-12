# A minute with Flow: the film on the Start page (design)

Status: approved by Nguyen on December 11 (the layer over Flow, line A, ending 2, the words "A minute with Flow",
a direct link). Not built.

## Intent

Flow is now a portfolio piece. Visitors who land on it should be able to watch Flow's one-minute film, and the
film should be the site itself, not a video of it. The film was made for Flow as a live browser piece: paper
scenes drawn in 3D, the real Flow interface replaying a recorded conversation, the music and synthesized sound
effects on one clock, and a receipt that shows the viewer's own date and time. Playing that live keeps it
authentic. A visitor is invited in from the Start page, watches the film in a layer over Flow, and is handed back to
the working store at the end: the film's last shot turns into Flow's Start page, with the cursor waiting in the ask
box.

## Goals

- A quiet line on the Start page, under the example questions: a verdigris-ringed play mark, then
  **"A minute with Flow"**, then a lighter **"· sound on"**. Same voice and size as the hint line above the
  examples (sans, 13 to 14 px).
- Shown only on laptops, desktops and iPads: when the screen's shorter side is at least 700 CSS px
  (`Math.min(screen.width, screen.height) >= 700`). Phones are at most about 440 px even sideways, and every iPad
  passes. Decided by screen size, never by the browser's name (iPadOS reports itself as a Mac).
- Clicking it opens a full-window layer over Flow: Flow's page sinks into the film's dark, and the film's title
  screen waits for one more click or tap, which is what lets every browser (Safari above all) start sound. The
  title screen reads "A minute with Flow" with "sound on" and a play mark; while the film loads it says so quietly.
- The film plays as it did on the talk day, from its locked build, with one exception: its ending.
- **The hand-off (ending 2).** After the end card's "Flow." and "Simply ask" have settled, the film's paper
  brightens into Flow's page while the wordmark and "Simply ask" travel from the film to their places on the Start
  page; "Simply ask" softens its capital S into "simply ask" and the slogan grows leftward, letter by letter, into
  "The store where you simply ask". Then the rest of the Start page fills in with its usual entrance (the hint, the
  example slips, the film line, the ask box), and focus lands in the ask box. The music's last chord rings under it
  and ends with the track. The approved sketch, about 7 s, lives in the private orchestration folder
  (`.superpowers/brainstorm/…/copy-and-handoff.html`): end card held 1.4 s, travel 2.4 s with an ease-in-out,
  the S-to-s dissolve 0.45 s, letters 38 ms apart (each 0.9 s, Flow's `soak` easing, from 3 px blur and 6 px to
  the right), then Start's own entrance. The real timing takes its cue from the music, not from the sketch.
- Close at any time: a close mark in the layer's top-right corner and Escape (also when focus is inside the film).
  Closing mid-film fades the sound out quickly (about 0.3 s), fades the layer, and returns focus to the film line,
  with no hand-off choreography.
- On iPad held upright, the title screen asks the visitor to turn the iPad sideways and shows the play mark only in
  landscape (upright, the film's 16:9 frame is 768 px wide and its interface text would be about 6 px).
- iPad in silent mode still plays the music.
- **A direct link** (Nguyen): `nguyennhattran.com/flow/film` (with or without the trailing slash, and `/film` on
  the run.app address) opens Flow with the film's layer already open at its title screen: one tap to play, as
  browsers require for sound, then the same hand-off into the normal Start page. Closing it early also lands on
  the normal Start page. Where the screen rule fails (phones), the link opens Flow's normal Start page with one
  quiet line saying the film plays on a laptop, desktop or iPad (my call).

## Non-goals

- No phones, no video file (MP4 or otherwise), no autoplay, no pause or seek controls, no analytics.
- No change to the API, the agent, the data or any other part of Flow's behaviour.
- No change to how the film plays in the talk app (`nack-inc`): every change to the film is behind an embedding
  mode that only Flow turns on.

## Anti-goals (a failure even if it works)

- Flow's ordinary visit gets slower or riskier. The film's code, music and textures load only after the click; if
  the film fails to load or crashes, Flow underneath is untouched and the layer closes with a quiet note.
- The film behaves like a pop-up or an ad: it never opens or makes sound by itself.
- The hand-off shows a seam: a jump, a flash, a doubled wordmark, a font change or a blank frame between the film's
  last picture and Flow's page.
- The film's code, music or recording land in the public repo.

## Constraints

- **Production is locked** for grading (tag `lock-2026-12-11`). This change needs a redeploy of `flow-web` only,
  on Nguyen's word. The API is not touched. Today `docker/deploy.py web` ends by rewriting the API service's
  `CORS_ORIGINS` even when the value is unchanged, which can create a new API revision; it changes to update that
  setting only when the list would actually change (the web service's addresses do not change here), so this
  deploy leaves the API alone (builder's check-and-skip, my call). Rollback: route `flow-web`'s traffic back to the
  previous revision.
- **The film is public on the site** (Nguyen's choice, for portfolio visitors): anyone can load its code, music and
  photos from `/film/`, as anyone can load Flow's own. The repo still holds none of it (next item).
- **The film is locked** (`presentation` repo, tag `ad-lock-2026-12-10d`). Nguyen approved unlocking it for exactly
  the changes below by choosing ending 2 (which needs the film to report its end card) and the layer (which needs
  iPad sound). The result gets a new lock tag; the talk app's build script then names that tag.
- **The film stays out of the public repo** (my call). Its source is the private local repo `presentation/` (no
  remote), beside this repo, and stays private as a project; the repo stays what it was plus Flow's side of this
  feature, with no large built files or music in its history. The public repo holds only Flow's side: the line, the layer, the hand-off and the build hook.
  Someone who clones the public repo and builds without `presentation/` gets Flow without the line.
- Public text rules for anything committed here: neutral wording, no other teams, nothing about how the talk went.
- Same origin: the film is served by `flow-web` itself at `/film/` (so `nguyennhattran.com/flow/film/` through the
  gateway, and `/film/` on the run.app address). No path may contain `ad` as a segment: ad blockers hide images
  whose address holds such a segment (the film's shopper photo was hidden once at `/ad/img/`). The gateway needs no change (it
  already strips `/flow/` and forwards everything to `flow-web`).
- The film's built URLs must be relative, so the same build works under both addresses (the talk app's build used
  an absolute base and rewrote five root-absolute paths in the film's code: `nack-inc/scripts/build-ad.sh`,
  `scripts/ad_paths.py`).
- `flow-web`'s image is built by Cloud Build from `git archive HEAD` of named paths (`docker/deploy.py`,
  `docker/cloudbuild.yaml`), so files outside the repo or ignored by git never reach it unless the deploy adds
  them on purpose.
- Respect `prefers-reduced-motion`: the hand-off becomes a plain cross-fade from the end card to Flow's Start page
  (no travel, no letter growth). The film itself still plays: the visitor chose to play a film.
- Accessibility as Flow's other dialogs (F67's detail view): the layer is a modal dialog named "A minute with Flow",
  the page behind is inert, focus moves into it and returns to the film line, Tab stays inside it, Escape closes it.

## Approaches considered

**How the film reaches the page.** (1) **A layer over Flow** (chosen): Flow opens the film in a full-window layer
above itself and takes the page back at the end, so the return can be seamless and the film's code loads only on
demand. (2) A separate page: simpler, but both trips are full page loads, so the return feels like a reload. (3)
Rebuilding the film inside Flow's React app: the smoothest in principle, but it rewrites the locked film and ships
its 3D engine to every visitor.

**Where the film is hosted** (my call). (1) **Inside `flow-web`'s image** (chosen): one service, same origin, one
deploy, no gateway change; the deploy builds the film from `presentation/` at its lock tag and adds it to the
image, which records both versions. (2) Its own static service behind the gateway at `/flow/film/`: keeps Flow's
image purely its commit, but adds a service, a gateway change and a second cold start. (3) Committing the built film
to the repo: the simplest pipeline, but it publishes the film's code and music on GitHub.

**Where the line sits** (Nguyen chose A). (A) A quiet line under the example slips. (B) A washi ticket in the top
right corner: easy to miss. (C) A small label beside "Demo": most visitors would not find it.

**How the film ends** (Nguyen chose 2). (1) The film fades to black as on the talk day, then Flow's page comes
back: a clean break. (2) The film turns into the site, as in Goals.

**Words** (Nguyen chose the first). "A minute with Flow", "See Flow in a minute", "The story of Flow", "Why Flow
exists".

## The design

### Flow's side (this repo, `web/` and `docker/`)

- **The film line**: part of the Start page, below the example slips, in Start's entrance (it soaks in with the
  rest). Rendered only when the image holds the film (a build-time flag the deploy sets, for example
  `VITE_FILM=1`) and the screen rule passes. A real `button`.
- **The layer**: a full-window modal over the stage, created on the click or by the direct link (the iframe does not exist before).
  It contains the film in an iframe (`film/` relative to the page, plus the embedding flag) and Flow's close mark.
  Opening: Flow's page sinks into the film's dark over about 0.6 s while the film loads behind its title screen.
- **The hand-off**, driven by messages from the film (below): Flow draws its own wordmark and "Simply ask" exactly
  over the film's, has the film drop its own, then runs the choreography in Goals, removes the iframe once the film
  says it is done, and replays Start's entrance for everything but the wordmark and the tagline.
- **The build**: `docker/deploy.py web` builds the film from `../presentation` (override with an environment
  variable) at its lock tag into a staging folder outside the repo, adds it to the Cloud Build source as `film/`,
  and sets the build flag. `docker/web.Dockerfile` copies it to `/usr/share/nginx/html/film/` and writes which tag
  it came from (`film/BUILT-FROM.txt`). Without `presentation/` the deploy says so loudly and builds Flow without
  the film. A tag mismatch is named loudly but built, as the talk app's script does.
- **nginx**: `/film/assets/` immutable for a year like `/assets/`; the rest of `/film/` revalidated like the page;
  `/film/` must serve the film's `index.html`, not fall through to Flow's front-page redirect.
- **Docs**: a new decision (F101) in `ARCHITECTURE.md` with its rationale, the UI and deploy sections updated,
  and `docs/deploy.md` updated; README gets one neutral line.

### The film's side (`presentation/`, private)

An embedding mode, on only in the build made for Flow (a build-time setting, `VITE_FILM_HOST=flow`, so the copy
served by Flow can never show the talk's title screen); without it the film behaves exactly as at
`ad-lock-2026-12-10d`.

- **Title screen**: Flow's words instead of the talk's ("Flow, the ad. Click or press Space to play"); it stays
  visible (the talk version fades it to a trace after 3 s); "Loading…" until the film is ready; the iPad
  turn-sideways note in portrait.
- **Input**: the click or tap on the title screen, or Space or Enter, starts it. During play, clicks and keys do
  nothing (no seeking with arrow keys); Escape is forwarded to Flow as a close request.
- **Sound**: `navigator.audioSession.type = "playback"` where the browser has it (Safari 16.4 and later), before
  the audio context starts, so iPad silent mode does not mute the film. On a close request the music fades over
  about 0.3 s.
- **The ending**: at the hand-off moment (after "Simply ask" has settled at 52.35 s plus its entrance, before the
  picture fade at 56.22 s; exact beat chosen with the music) the film posts the on-screen boxes of its wordmark and
  of "Simply ask" (window coordinates; the iframe fills the window), and its font size and weight for each. On Flow's reply it hides those two texts in the same frame and holds the rest of the
  picture still (it stops rendering), lets the music finish, then posts that it is done. It never fades to black
  in this mode.
- **Messages**, both directions through `postMessage`, checked by origin and by a type tag, for example
  `{ type: "flow-film", event: "ready" | "playing" | "handoff" | "done" | "close" | "error", ... }` from the film and
  `{ type: "flow-film", command: "took" | "close" }` from Flow.
- **Outside Flow**: opened directly (not inside a frame), the film sends the visitor on to Flow with the layer
  open (the direct link in Goals), so the film always plays inside Flow and always ends in its normal UI.
- **Lock**: when Nguyen approves the result, tag it (for example `ad-lock-2026-12-11-flow`) and point the talk
  app's `build-ad.sh` at the new tag (its behaviour unchanged, since the talk never sets the flag).

## Testing

- Flow (Vitest, Testing Library, as the repo's other UI tests): the line's visibility rule (screen sizes, build
  flag), the dialog (opens on click only, iframe absent before, Escape, close mark, focus return, inert page),
  the direct link (opens the layer at its title screen on a large screen; on a small one the Start page and its
  note),
  the message handling (wrong origin or type ignored; `handoff` starts the choreography; `done` removes the iframe;
  `error` closes with a note), the reduced-motion path. `make lint test` for the web.
- The film: `npm run typecheck` and its `node --test` scripts in `presentation/`; the talk mode still renders
  exactly as before (its frame-capture script against a few times, compared with the locked build).
- In real browsers, by the builder: Chrome and Safari on the Mac, Firefox, and the iPad simulator in both
  orientations (title screen, sound after the tap, the hand-off with no seam, close mid-film). Silent mode cannot be
  simulated: Nguyen checks the music on a real iPad if one is at hand.
- After the deploy, on Nguyen's word: the Start page through the domain, the film end to end, and the chat still
  answering (one question).

## Release order (Nguyen, December 11)

- **Develop normally:** commits go to `main` and are pushed as usual while the lock holds. Pushed code is inert on
  the live site until a deploy, and the line stays off in any build without the film.
- **Nguyen sees it locally before any deploy:** a local run of the exact `flow-web` image the deploy would build,
  film included, at a localhost address (`docker build` of `docker/web.Dockerfile` with the film staged, then
  `docker run`), against the live API or the scripted demo. He watches the film and the hand-off there and gives
  the word to deploy, or asks for changes.
- **Then the deploy**, `flow-web` only, and the post-deploy checks in Testing.

## Left to the builder

The exact hand-off beat and how the travel is timed to the music; how Flow draws the travelling text (the sketch
lays it out at the film's size and scales it down so it stays sharp); how the direct link reaches Flow (in
the film's page or in nginx) without loading the film twice or breaking the gateway's prefix; the loading and
error copy; how the deploy
stages the film's build; how the film learns Flow's origin for its messages; the component and file names.

## Amendment: the lights-down entrance (December 12, approved by Nguyen)

Nguyen watched the local build: the hand-off at the end is right, but the way in was not (two clicks, then a black wait
behind "Loading…"). The entrance now matches the exit. This section replaces the title screen, the second click and the
iPad turn-sideways screen described above; everything else stands.

- **One click.** The click on the film line starts a sound engine (a Web Audio context, plus
  `navigator.audioSession.type = "playback"` where it exists) in Flow's own page, silently, and lends it to the film,
  which plays through it. Nothing is heard until the film's first frame. Flow closes the engine when the layer is gone.
- **The page lifts off.** On the click the Start page's pieces leave in reverse order of their entrance (the ask box and
  the slips first, the wordmark last), as ink lifting off (Flow's `fade-ink` keyframes and `--lift` easing).
- **The lights go down.** At the same time the light on the page dims over about 2.5 s: Flow's warm paper, a cool dusk,
  then the film's night (black at the end), as if a lamp were turned down, edges first. The film loads underneath.
- **The film rises.** When the dim has reached black and the film has said `ready`, Flow shows the frame (its own first
  picture is black too) and sends the new `play` command; the film starts at its 0 s, fading up from black into 3 a.m.,
  with its music.
- **A long load.** If the film is not ready when the dim ends, the dark holds; after about 1.5 s Flow's verdigris dot
  breathes faintly in the middle until the film starts. The 30 s limit (counted while the page is visible) stands.
- **Closing during the dim or the hold** (close mark, Escape) brings the lights back up and the page inks back in.
- **Less motion:** a plain 0.6 s fade to dark, no lift-off stagger.
- **The direct link** has no click to start sound with, so it opens dark with one quiet line, "A minute with Flow ·
  click to start · sound on"; that click starts the engine and the film (or the hold, if it is still loading).
- **A browser that still refuses the lent engine** (rare): the film shows one quiet "Click to start" line on the dark
  and starts on that click.
- **iPads** (Nguyen: a niche case; no special work): they get the same entrance; no turn-sideways screen.
- The talk build of the film is unchanged. The film's Flow mode drops its title screen and play mark, waits for `play`,
  and uses the lent engine when it is usable.

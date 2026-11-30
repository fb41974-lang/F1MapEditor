# Changelog

## 0.7.1

- Per-corner settings `kurven.einzeln` (range in metres from the finish, matched to the corner apex): kerbs, gravel bed,
  distance boards, AI corner speed factor (`curvature_modifiers` of the braking lines in that corner), name; editor page
  *Corners (each)* with game corner numbers, map click selects the corner
- Corner bollards: the game's `dynamic_corner_bollard_a` (`PhysicsEntity` with `PYRB` body and chunks) per corner,
  resources copied read-only from a game track, clones of a carrier `PhysicsEntity`, shown on the map
- Tooltips for all 124 property fields, category-specific where a field name has several meanings
- Starting grid and grid boxes centred on the asphalt; PH-01 checks grid slots against the road edges (world offset
  applied) instead of a fixed 7.5 m from the centreline
- Shared carrier: own textures (`umg_`, `pol_`, `wt_`, `asph_`, `astr_`, `skid_`) stay in the track add-on and do not
  change the carrier id; automatic pit exit line length accepted by the parameter check

## 0.7.0

- Pit lane distance profile `boxengasse.verlauf` (monotone interpolation, bit-identical without it), diagram under Pit
  lane with draggable points (`boxenverlauf.py`), check BO-09 (pit lane folds on the inside of a corner); Issue #8 I8-4
- Pit speed limit start `boxengasse.limiter_start_m`, handle on the map, ranges of both limit lines drawn next to the pit
  lane; the build keeps all boxes and garages inside the limit (10 m margin) and never starts it before the white entry
  line, check BO-10
- PR #9 (fb41974-lang): editable white pit entry/exit lines, pit TS volumes aligned with the exit line, AI pit trigger
  through the whole pit route; merged with the defaults and corner rules of 0.6 (exit lane ends ≥ 120 m before the next
  corner and 30 m before its braking point, exit line shortened before corners, pit line on the fast lane), degenerate TS
  gates fixed, dense AI gates only at the line transitions, check BO-08
- AI corner factors (`curvature_modifiers`) from the corner radius instead of the carrier's order; flat-out kinks dropped
  before corners are merged; start gantry moved with the start lights
- Pit line on asphalt, AI entry lane, safety car main zone after the pit exit (ZO-05), height without overshoot (GE-05),
  AI kerb use, kerb colours, gravel blend, no-barrier ranges, cross-section apply only changed values, catalogue
  previews, tooltips (Issue #8)
- Fixed: replay cameras stayed visible with an unticked layer while a camera group or the Cameras tool was selected

## 0.6.0

- 3D view (View → 3D view, Ctrl+3 in its workspace, Ctrl+Shift+3 in its own window, Qt Quick 3D): mesh from the
  racing-line run, test lap at racing-line speed with onboard, chase and TV cameras, editor camera (orbit around the point
  under the mouse, zoom to the mouse, pan, double-click to fly there, right mouse + W A S D Q E to fly, speed by height),
  layers, time of day, textures, sky and sun, own GLB models and the game's models (read-only, cached), editing objects in
  3D (select, move, rotate, delete), view cone of the 3D camera in the 2D map
- Game look in the 3D view: surfaces with the build's UVs and the game's textures (asphalt or chosen track surface,
  kerb atlas with end pieces, sausage kerbs, grass/gravel per landscape and colour tone baked into the texture, concrete,
  artificial grass), outer terrain of the carrier with the build's mountains and maps, ground cut exactly at the hole,
  garages, pit perches and braking boards from the build steps, and the game's models of the environment; SpeedTree
  plants as GPU instances (level of detail 1, one part per material, cut-out leaves). Read only from the carrier package
  and the game folder, cached under the local application data folder; missing parts are calculated in parallel
- Loading: loading indicator, mesh of the 3D view stored next to the project and reused for the same definition, game
  look index read without a worker process (first time about 15 s instead of about a minute), game models loaded in one
  job, height grid vectorised (also speeds up the build); no flicker of the main window when the 3D view opens first
- Braking boards with their distance and grid slots in the 3D view
- Automatic updates: GitHub `releases/latest` at most once a day (Help → Check for updates …, can be switched off),
  dialog with the release notes, download with SHA-256 check, folder swap after closing, "What's new" once after the
  first start of a new version
- Workspaces Track, Environment, 3D, Review and All (Ctrl+1 … Ctrl+5) in one toolbar with the tools of the workspace;
  panels, tabs and splitter sizes remembered per workspace, View → Workspace → Reset this workspace. Tool Environment
  renamed to Place, project info in the status bar
- Kerb types: sausage kerbs (TRN~ code BUMP, Portimão sausage-kerb material, height/width/distance/piece length/gap,
  check WU-01), raised kerbs with profile, negative kerbs (rumble physics), double kerbs, white end pieces, artificial
  grass run-off (textures copied read-only from the game folder)
- Animations: rigid node animation from glTF (AnimModel + AnimClip, translation/scale/rotation), *Play animation* per
  model, animated materials water / scrolling text / flag (glTF extras `f1_effect` or `modelle.json` → `effekte`),
  check MO-08
- Environment: rows along the track, bands between two stations, infield filling, *Over the track* for gates and
  bridges, foundations on slopes, model library for all projects, Swofty add-ons in the clean-up window
- Visibility corridor chosen automatically when there would be too many PVS cells
- Track surface templates keep only their brightness by default (*Keep the template's colour tone* for the tint)
- Fixed: greenish/olive track edges (dust colour of the template, macro-map grass on the asphalt), grass patches over
  wide road triangles in the 3D view
- Install in launcher (and start): `swofty addons list` runs as a background step instead of blocking the window for up
  to 60 s; the Build window is busy during installation and game (no second build, Cancel during the installation,
  not during the game) and names each step (checking add-ons, installing, enabling, game running, reading the session)
- Distribution about 240 MB unpacked (Qt Quick, QML and Qt Quick 3D are included now)

## 0.5.1

- Track surface and tyre marks (Build window, Advanced): choose the asphalt and the dark tyre-mark strip of an F1 25
  circuit instead of the Portimão carrier's. At build time the textures and the matching material values are copied
  losslessly from the game folder (read-only) into your package; the pit lane stays Portimão. The list comes from a
  fixed catalogue (`ego-werkzeuge/strecke/daten/fahrbahn.json`, circuits with identical textures merged) with small
  previews; `python -m strecke.asphalt_vorlagen analysieren <game folder>` rebuilds it after a game update. Default is
  the carrier, which leaves the package unchanged. New checks FB-01 (unknown surface) and FB-02 (game folder missing).
  Command line: `neue_strecke_tool.py bauen --asphalt-vorlage NAME --skid-vorlage NAME`. Contributed by Ftoaster
  (PR #7). Tested in the game with the Abu Dhabi surface and the Losail tyre marks

## 0.5.0

- Own 3D models from Blender: Import model … in the environment catalogue adds a model (glTF .glb, also .gltf/.obj) to the project (subfolder modelle). It appears under Own models with a preview and notes and is placed, turned and grounded like any other model. The build creates the game resources of the model (geometry, levels of detail, materials, textures) and puts them in your package, no game files are copied for it. Objects named …_LOD1, …_LOD2 become distance versions. Supported: base colour, colour texture, normal map, metal/roughness, transparency (Alpha Blend), cut-outs (Alpha Clip) and double-sided faces. Optional box collision per model (Collision tick in the details, off by default). New checks MO-01 … MO-07 and UM-11 (collision box touches the road or pit lane). Guide for Blender users: docs/own_models_blender.md (German short version: own_models_blender.de.md); also in the ZIP (docs folder) and named in the F1 help
- The build profile used by the command line tools (recommended) now also adapts the AI driving data, so the driving aid's braking zones match the corners of your track, as the editor option already did
- Building for the EGO GameDatabases Editor / Track Installer (including "Transfer to game") is deprecated and will be
  removed in a future version: the build dialog shows a warning banner with a button to switch to Swofty Launcher, and
  every such build logs a warning. Swofty Launcher is now the default build target for projects without a saved choice
  (saved choices are kept)

## 0.4.0

- Korean as third interface language (contributed by [Ftoaster](https://github.com/Ftoaster), PR #6): View → Language
- Own flag in the game menu: the build dialog has a Flag row; pick any image and the build makes the three flag pictures of
  the track from it (instead of the Portuguese flag of the carrier track)
- Leftovers of the carrier track follow your track: garage props, rain blockers, light probes and pit-wall scenes move to
  the new pit boxes, the podium moves with them, intro cameras fly along your centre line, Portimão's sound occluders are
  switched off and the training programme is made from your corners (on by default)
- Environment objects show which way they face: buildings, tents, screens, grandstands … are drawn as their real
  footprint, turned exactly as in the game, with an arrow to their front. The front comes from the game's own tracks
  (125 models, e.g. grandstands and big screens face the track there) or is assumed from the long side; if the arrow is
  wrong for a model, Front +90° fixes it for all objects of that model. Rotate with the round handle at the arrow
  (Shift: 15° steps), Ctrl+wheel (Shift: 1°) or R/Shift+R; T or Face the track turns the selection towards the track
- Objects no longer float: the build puts the footprint on the lowest visible ground point below it (slopes of hills and
  verges), lowers models whose geometry starts above their origin (big screens floated up to 2 m) and reads the height
  from the visible ground instead of the driving physics (up to 1.4 m off next to the track). Per object, Ground can be
  set back to the model origin. New checks UM-09 (object on a slope) and UM-10 (object left out, no ground)
- New check KI-08 (error): a track on which the AI never has to brake (for example an oval without tight corners)
  makes the game hang about 15 s after the race start (issue #5). The check names the speed range and asks for a tight
  corner or a chicane
- Shorter pit lanes: if the straight is short, the entry and exit transitions and the grass strip shrink automatically,
  so a pit lane can be about 310 m long instead of 530 m (hint BO-06 tells you). Pit boxes are 13.2 m apart instead of 14 m
- The light theme is removed; the editor always uses the dark theme (old projects with the light theme open dark)
- Height as colour (View → Map layers): the track coloured by height (blue low, yellow high) or by gradient, on the map
  and in the height profile. With the height profile or banking tab open, the mouse marks the same place on the map and
  in the profile

## 0.3.7

- Live map under the track, in true metres (contributed by [Ftoaster](https://github.com/Ftoaster), PR #3): Project → Live map. Satellite (Esri) or street (OpenStreetMap).
  The map does not stretch when you zoom. Alt+drag moves it, Shift+Alt+wheel rotates it. Tiles are cached in
  %LOCALAPPDATA%\Mapeditor\tiles and are not stored in the project
- F1 25 is found in every Steam library (read from Steam's own library list), not only in the usual folder names. If
  the game is still not found, the editor asks for the folder once and remembers it (Tools → Set F1 25 game folder …).
  The environment catalogue and the game-track templates then work without setting EGO_SPIELORDNER
- Straight lines and corners: Edit → Make corner turns control points into corners with a fixed radius (15 m by default,
  editable in the point properties). The track runs dead straight between corners, also when the lap is closed between two
  corners, instead of bulging or swinging out. Edit → Align to line puts the inner points of a selection exactly on a line
- New check SA-01: warns when the starting grid reaches into a corner or onto banking, and says how many slots fit on the
  straight
- The pit lane is limited to the straight automatically (no longer into banked corners, at most 45 % of the lap, always
  room for all pit boxes); hint BO-06 says when it was shortened
- Fix: corner zones of the racing line (drl) that overlap across the finish line are merged instead of reported as ZO-04

## 0.3.6

- Carrier package setup: if the Portimão mod is missing, Check and build asks whether you saved it elsewhere or still need
  to download it (also under Tools → Set up carrier package …, and as a note when the Build window opens). The download
  button opens the Overtake page in your browser (the download needs a free Overtake account; the editor never asks for
  your login), then watches your Downloads folder read-only and offers the finished file. You can also drop the ZIP on the
  window or choose it. The editor checks the mod (right track, supported version 1.0.0 or 1.0.2) and copies it once to
  %LOCALAPPDATA%\Mapeditor\traeger for all projects; the original stays untouched

## 0.3.5

- Install in launcher: the shared carrier addon is found from the track addon itself and installed along with it when
  Swofty does not have it yet (if Swofty already has it, it is only switched on)
- The chosen swofty.exe is remembered for all projects, not only the one it was picked in
- Build window redesigned: a status card with state, phase chain with times and result (size, SHA-256 copy), the next step
  as the main button (Transfer to game / Install in launcher and start), messages sorted by severity with counts and a
  filter, one-line summary of the build settings
- Build window is more compact: folders and carrier are collapsed (they open by themselves when a build finds a problem),
  Build for / Grid / Track code and the options sit side by side, and the window never grows beyond the screen (it scrolls
  instead). The installation hint appears only for the Track Installer and only while the code is not in the game yet
- Input fields in the Build window are checked while typing (red border with reason); the window can be hidden during a
  build while it continues in the background, with progress in the main window's status bar

## 0.3.4

- Smoother mouse wheel zoom on the map: zooms around the point under the cursor, one wheel notch is always the same step
  (touchpads and fine-step wheels zoomed far too fast), no jump at the zoom limits

## 0.3.3

- World maps: the ground blend map no longer puts dirt patches on asphalt, kerbs and the pit lane (tracks built with
  world maps showed brown-green blotches on the road). Rebuild a track to get the fix

## 0.3.2

- Replays work on your own tracks: the build moves the carrier's replay, TV and pit stop cameras and their trigger zones
  to the new track (before they stayed where the Portimão track runs). A new map layer shows them, and under
  Properties → Cameras (replays) you can switch a camera group off, shift it along the track or move its cameras
- New Cameras tool (K) in the top bar: drag cameras freely and trigger zones along the track, or let the editor
  calculate them for the current track; lines show which cameras each zone switches to (read from the game's event graph)

## 0.3.1

- English is now the default language: a first start opens in English, and texts without a German translation show in
  English. A language chosen before (View → Language) is kept. Messages of the track tools are English first too
- The German interface also translates the import notes in the status bar and the texts of background tasks
- Load a track from the game: New from template lists all F1 25 tracks (read-only). Besides centre line, heights and widths
  it can take over the pit lane, DRS and Straight Mode zones, the starting grid, kerbs, gravel and barrier distances from the
  driving physics, and the scenery (trees, buildings, tents) as environment objects. Packages made from an original track are
  for your own use only
- Templates that do not fit into the game world are rotated first and only scaled down if rotating is not enough; the game
  world offset is set when a track only fits shifted into the hole of the outer terrain
- The rotation handle on the map is labelled in the selected language (it always said "drehen")
- Tight hairpins of imported tracks no longer fold the track edge (Bahrain, Shanghai, Austin)

## 0.3.0

- Trace a track from an image: load a map picture or paste a screenshot (Ctrl+V), measure the scale on its scale bar, click a few support points in driving direction, and the editor finds the track between them. It only takes over a lap that is complete, does not cross itself and drives no part twice; red rings show where the lap is wrong, an orange "B" offers a second possible way
- Scale track: Edit → Scale track … makes the whole track larger or smaller by a factor or brings it to a target length in metres; sections, zones and the environment move along, heights and widths stay

## 0.2.2

- Combine tracks (issue #2): copy and paste track points with Ctrl+C / Ctrl+X / Ctrl+V, also between two editor windows. A pasted piece joins the open end of an open track with its fitting end, red rings show where it overlaps the track, and new commands open a lap at the selection, cut an overlap and reverse a piece
- Pit lane speed limit 60 or 80 km/h (the values of the game's tracks); race data writes it to the game with the time a pit stop costs
- Race data also sets the leaderboard minimum lap time from the track, so short tracks no longer inherit 66 s from the base track
- White lines no longer show holes: the track now lies under the painted lines as on the original tracks, so worn paint shows tarmac instead of a see-through gap
- Known issue: through Swofty Launcher the gate to your pit crew is missing when you drive into the pits yourself

## 0.2.1

- Pit lane on the left works: the build sets the track's mirror flags (`pitMirrored` and friends) like the original left-side tracks
- Shared carrier for Swofty Launcher: the Portimão textures sit once in a carrier addon, each track is 0.45 GB instead of 3 GB
- AI cars leave the pit lane on an exit lane and join the racing line before the next corner, instead of cutting across the track

## 0.2.0

- New build target Swofty Launcher: an addon with its own track code and its own track name in the game's menus, no installer slots
- New check KI-07: an AI route on which the passing space never changes crashes the game as soon as an AI car drives it
- Laps, fuel, tyres and AI lap times are worked out from the track, for both build targets
- Buttons to install an addon in Swofty Launcher, and to start the game from there, with a summary of crashes afterwards
- Grid option for 26 cars: grid slots, garages and pit boxes for the track (the cars themselves need a grid addon)
- The build dialog only shows the buttons you can use right now, Clean up moved to the Tools menu

## 0.1.3

- Works with the Portimão mod 1.0.2 (the current download) as well as 1.0.0 (see issue #1)
- On mod 1.0.2 the carrier's trees, old distance boards, zone signs and sponsor areas no longer float over the new track, and the road, kerbs and
  lines use the generated ground maps (the mod keeps copies of them under hashed names)
- Garages of the 2026, story and MyTeam variants move to the new pit boxes
- The AI timing tables keep the carrier's resolution on long tracks when they would otherwise exceed the size the game loads (300 MB estimate);
  with mod 1.0.0 nothing changes
- The build checks the carrier right after unpacking and names the mod version when it does not fit
- The build warns about carrier layers it has no rule for, so a future mod version does not go unnoticed

## 0.1.2

- Fill gaps now also works for two selected neighbouring points when the lap has no large gap
- Fill gaps stays off until the lap is closed and says why, instead of failing after the click
- Error messages, warnings and build phases now appear in the selected language
- Builds work when the output folder is on a different drive than the program
- Large rings with no tight corner can be built: corners are found from the strongest curvature and long corners take all braking lines
- The check reports a track outside the outer terrain hole and names the game world offset that fixes it

## 0.1.1

- Close/Open lap is back in the toolbar, next to the drawing tools, and lights up while the lap is open
- With fewer than four points the button is greyed out and says why
- A closed lap with fewer than four points can be opened again

## 0.1.0

First public version.

### Editor

- Track editing with control points or segments, height and banking profiles, cross-section per range
- Edge angle beside the road: level, following the track, or a fixed angle, shown live in the cross-section view
- Connected selections become the cross-section range automatically
- Racing line, braking points, corners, sectors, DRS and Straight Mode zones
- Pit lane, grid, environment objects, hills and mountains
- Rule check with messages linked to the map
- Build dialog, quick swap with backup, playtest notes
- German and English interface, built-in help

### Build

- Own ground, racing line and surroundings maps, landscape (grass, desert) and colour tone options
- Garage modules of the carrier track moved to the new pit boxes
- Grid markings as on the original tracks
- Game folder detected automatically on all drives

### Known limitations

See "Known limitations" in the README, above all: pit lane on the right only.

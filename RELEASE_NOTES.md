Mapeditor is a Windows editor for designing your own tracks for F1 25.

## New in 0.7.1

- **Corners one by one:** the new page *Corners (each)* lists every corner as numbered in the game (T1 …) with its radius, speeds and boards, and lets you set kerbs, gravel bed, distance boards and the AI corner speed for each corner. Click a corner number on the map to jump to it. Not yet tested in the game
- **Bollards that cars can knock over:** set a number of bollards per corner on *Corners (each)*, inside or outside. They are the game's own orange corner bollards (as in Miami or Bahrain), copied read-only from a game track in your game folder when you build. Not yet tested in the game
- **Every property explains itself:** all fields in the Properties table now have a tooltip, and fields with the same name explain what they mean in the chosen category (e.g. the width of the road, the kerbs or the pit lane) (Issue #8)
- **Fixed:** the starting grid is centred on the asphalt, so an asymmetric road at the start no longer stops the preview with *Grid slot lies outside the road*. The build no longer reports grid slots on a wide start straight as off the road (check PH-01 now uses the real road edges instead of a fixed 7.5 m)
- **Fixed:** with a shared carrier, a track with textures copied from your game folder (environment models, bollards, landscape, track surface templates) no longer creates its own 2.6 GB carrier add-on. Those textures now stay in the track add-on

## New in 0.7.0

- **Pit lane with a free distance profile:** shape how far the pit lane lies from the track along its length in a new diagram under Pit lane: drag the points, double-click to add one, right-click to remove it (or type them under *Distance to track along the pit lane*). The pit lane can now split off early, even before the last corner, and run far from the track like at the Red Bull Ring (Issue #8). The new check BO-09 warns where the pit lane would fold on the inside of a corner. Not yet tested in the game
- **Pit speed limit where you want it:** Pit lane → *Speed limit starts after pit entry start* sets where the limit begins, independent of the shape of the pit lane; the end was already adjustable (*Pit speed release line before exit*). Both are draggable on the map, thin lines next to the pit lane show how far: the limit always covers all pit boxes and garages. Check BO-10 says when a line had to be moved. Not yet tested in the game
- **Pit entry and exit lines (PR #9 by [fb41974-lang](https://github.com/fb41974-lang), thank you!):** the white pit entry and exit lines have their own lengths (Pit lane → *Pit entry boundary length*, *Pit speed release line before exit*, *Pit exit boundary length*) with handles on the map, and the pit lane areas follow the painted exit line, so the game no longer warns about crossing it when you leave the pits correctly. The AI keeps pit control until it has merged. Existing tracks: the pit entry starts up to 100 m earlier and the exit line ends up to 90 m later than before, but never closer than 120 m before the next corner (new check BO-08)
- **Smoother pit entry and exit:** the pit line keeps the whole car on the asphalt where the pit lane begins and ends (before, it ran half a car onto the grass), and AI cars heading for the pits move to the pit side of the track gradually up to 200 m before the pit lane instead of crossing the track at the last moment (Issue #8)
- **Faster, safer AI in corners:** every braking line now gets a corner speed factor from the corner radius at that point. Before, the factors were inherited from unrelated Portimão corners, so the AI was too fast in some fast corners (grass, spins) and about a second slower than a player in tight ones (Issue #8)
- **AI uses kerbs** (Racing line → *AI uses kerbs*, e.g. 0.5): the AI's limits reach the white line and kerbs as on the game's tracks; the lap time in the Analysis tab now explains what it is (Issue #8)
- **Starting lights on their gantry:** the carrier's start lights, the start gantry they hang from and the repeaters now stand over your start line instead of being removed (Issue #8)
- **Safety car zone** ends just after your pit exit as on the game's tracks, not at a fixed 474 m (new check ZO-05). Tested in the game: the safety car leaves and enters the pits cleanly and the phase ends only when all cars are behind it
- **Height without overshoot:** points at the same height now give a level stretch and ramps end without a bump. Before, the height followed the curve through the points and could swing up to half a metre above or below them (Issue #8). New projects use it automatically; for existing projects tick *Height without overshoot* under *Centreline: smoothing, transitions*. The new check GE-05 points it out
- **Kerb colours:** choose the colour of the kerb stripes (Kerb → Stripe colour: blue, green, yellow, orange, black or #rrggbb); white stays white (Issue #8)
- **Gravel looks like gravel:** gravel beds no longer show grass and a green tint (Issue #8)
- **No barrier** per range and side (Cross-section tab): an open run-off, e.g. on the inside of a corner where a far-away barrier is impossible; the build now says when it had to bring a barrier closer than you set (Issue #8)
- **Cross-section: only apply changed values** (on by default): Apply writes only the fields you changed, so widths, banking or kerbs set elsewhere in the range stay (Issue #8)
- **Real previews in the catalogue:** models are shown as a small textured, shaded 3D view instead of a one-colour silhouette (Issue #8)
- **Tooltips everywhere:** every button, field and list in the main window and the Build window now explains itself on hover (Issue #8)
- **Fixed:** replay cameras did not disappear from the map when their layer was unticked while a camera group or the Cameras tool was selected
- **Fixed:** the Environment selection on the right was squeezed on smaller screens until its fields overlapped; the right column now scrolls instead. *Segment start* explains why it is empty on control-point tracks (Issue #8)
- **Fixed (since 0.6.0, missing in its notes):** pit garages of box 12 on the grass when the pit lane has fewer than 11 boxes (check BO-07 now raises the count to 11)

## New in 0.6.0

- **3D view:** see your track in 3D without building it. Workspace *3D* (Ctrl+3) shows map and 3D view side by side, *View → 3D view in its own window* (Ctrl+Shift+3) opens it separately. Drive the lap at racing-line speed (Play, onboard, chase and TV cameras), look around with the editor camera (drag to orbit around the point under the mouse, wheel zooms to the mouse, right mouse + W A S D to fly, Home shows the whole track, F focuses), switch layers (racing line by speed, DRS, braking boards, grid, sectors), set the time of day and move, rotate or delete objects directly in 3D (Tab). The 2D map shows where the 3D camera looks
- **Game look:** one button switches the 3D view to the real surfaces of the game (asphalt or the chosen track surface, kerbs with their white end pieces, sausage kerbs, grass and gravel in the chosen landscape, concrete, artificial grass), the outer terrain of the carrier with your mountains and the colours of the build, the carrier's garages, pit perches and braking boards where the build places them, and the game's models of your environment, including trees, bushes and palms with cut-out leaves. Read-only from the carrier package and your game folder, cached locally (about 15 s the first time)
- **Fast 3D view:** a loading indicator instead of an empty view; an already calculated track appears right away, the game look comes from the cache, and hundreds of trees stay smooth
- **Automatic updates:** the editor checks GitHub for new releases (at most once a day, can be switched off), shows the release notes and on request downloads, verifies and installs the new version; after an update the release notes appear once (Help → What's new …, Help → Check for updates …). 0.5.1 does not have it yet, so this update has to be downloaded by hand once
- **Workspaces:** tabs at the left of the toolbar switch between *Track*, *Environment*, *3D*, *Review* and *All* (Ctrl+1 … Ctrl+5), each with its own panels, tabs and splitter sizes; next to them only the tools of the workspace. The *Environment* tool is now called *Place*, project name and save state moved to the status bar. View → Workspace → Reset this workspace restores the default
- **New kerb types** (Cross-section tab, per range and side), tested in the game:
  - **Sausage kerbs:** raised, rounded kerbs behind the kerb with the game's bump physics; height, width, distance, piece length and gap adjustable. New check WU-01 warns when one is within reach of the racing line
  - **Raised kerbs** with sloped edges, **negative kerbs** (a lowered strip with rumble physics) and **double kerbs**, chosen with *Kerb type*
  - Every kerb now starts and ends with the game's white, rounded **end pieces**
  - **Artificial grass** as run-off, with textures copied from your game folder (read-only)
- **Animations from Blender:** object animations in a glTF export (rotating, moving, scaling parts such as wind turbine rotors) play in the game; tick *Play animation* per model. Animated materials for water, scrolling LED text and waving flags (glTF extras or `modelle.json`). New check MO-08. Guide: section 6 of `own_models_blender.md`
- **Environment tools:** place rows of objects along the track (grandstands, fences, flags every x m, facing the track), plant a band between two stations or fill the infield (distance to the track and between objects, mix of species), mark gates and bridges as *Over the track*, put buildings on a *Foundation* on slopes, keep imported models in a **model library** for all projects, and manage installed Swofty add-ons in the clean-up window
- **Visibility corridor** for the build is chosen automatically when there would be too many cells (Build window)
- **Track surface colour:** templates keep only their brightness by default, so asphalt no longer looks green-grey; tick *Keep the template's colour tone* for the original tint
- The download grows from about 150 to about 240 MB unpacked (Qt Quick 3D for the 3D view)
- **Fixed:** greenish/olive track edges (dust colour of the surface template, grass of the macro map bleeding onto the asphalt)
- **Install in launcher (and start)** no longer freezes the Build window while it asks Swofty Launcher for its add-ons; the window shows each step in plain words (installing, game running, reading the session), blocks a second build meanwhile and can cancel the installation

## New in 0.5.1

- **Choose the track surface and the tyre marks:** in the Build window (Advanced) pick the asphalt and the dark tyre-mark strip of an F1 25 circuit, e.g. Abu Dhabi, Silverstone or Losail, with a small preview. The build copies them from your game folder (read-only) into the package; the pit lane stays Portimão. Default is the carrier as before. Tested in the game with the Abu Dhabi surface and the Losail tyre marks; Bahrain, Imola, Madrid, Melbourne and Suzuka supply only the base textures and are untested. Contributed by [Ftoaster](https://github.com/Ftoaster) in PR #7, thank you!

## New in 0.5.0

- **Your own 3D models from Blender:** export a model as glTF (`.glb`), press *Import model …* in the Environment tab, and place it like any other object. The build creates everything the model needs (geometry, levels of detail, materials, textures) and puts it in your package, no game files are used for it. Tested in the game: several materials, textures, three levels of detail and tens of thousands of triangles. Materials with colour, colour texture, normal map, metal/roughness, transparency (glass) and cut-outs (fences, leaves) work, also double-sided faces. Tick *Collision* for an invisible box around a model that cars bounce off. New checks MO-01 to MO-07 and UM-11 (collision box on the road). Step-by-step guide: `Mapeditor/docs/own_models_blender.md` in the source and in the `docs` folder of the ZIP (German short version: `own_models_blender.de.md`); the F1 help names it
- **Building for the EGO GameDatabases Editor / Track Installer is deprecated** and will be removed in a future version. The Build window shows a warning with a button to switch to Swofty Launcher, which is now the default target for projects without a saved choice
- The recommended build profile of the command line tools now also adapts the AI driving data, so the driving aid's braking zones match your corners

## New in 0.4.0

- **See which way objects face:** buildings, tents, big screens and grandstands are drawn as their real footprint with an arrow to their front. Rotate them with the round handle, Ctrl+wheel or R; T (Face the track) turns them towards the track. If the arrow is wrong for a model, Front +90° fixes it for all objects of that model
- **No more floating objects:** the build puts objects on the visible ground, also on slopes, and lowers models that start above their origin (big screens floated up to 2 m). New checks UM-09 and UM-10
- **Own flag in the game menu:** pick any image in the Build window (Flag row)
- **Leftovers of the carrier track follow your track:** garage props, intro cameras, podium and cut-scenes move to your track and pit boxes
- **Korean** as third interface language (View → Language). Contributed by [Ftoaster](https://github.com/Ftoaster) in PR #6, thank you!
- **New check KI-08:** warns about tracks on which the AI never has to brake (e.g. ovals without tight corners); the game hangs about 15 s after the race start on those (issue #5)
- **Shorter pit lanes** on short straights (about 310 m instead of 530 m)
- **Height as colour** (View → Map layers) colours the track by height or gradient; the light theme is gone, the editor is always dark

## New in 0.3.7

- **Straight lines and corners:** Edit → Make corner gives control points a fixed radius (15 m by default); the track runs dead straight between corners and closes the lap without an unwanted bend. Edit → Align to line lines up a row of points exactly
- **Live map under the track** in true metres, satellite or street: Project → Live map. Contributed by [Ftoaster](https://github.com/Ftoaster) in PR #3, thank you!
- **F1 25 found in every Steam library**; otherwise the editor asks for the game folder once and remembers it (Tools → Set F1 25 game folder …)
- **Better checks for ovals and short straights:** warning when the starting grid reaches into a corner (SA-01), pit lane limited to the straight automatically (BO-06), no more false ZO-04 warning at the finish line

## New in 0.3.6

- **Carrier package setup:** if the Portimão mod is missing, the editor asks and guides you: it opens the Overtake download page (a free account is needed; the editor never asks for your login), watches your Downloads folder read-only, checks the finished ZIP and keeps one copy for all projects. Also under Tools → Set up carrier package …

## New in 0.3.5

- **Easier Swofty install:** "Install in launcher" installs the shared carrier (shown as "type: files" in Swofty) together with your track if it is missing. The carrier holds only textures; your track is the other ZIP and needs it
- **swofty.exe remembered** for all projects
- **Clearer Build window:** status card with phase chain and times, the next step as the main button, messages sorted by severity, fields checked while typing, and a compact layout that scrolls instead of growing beyond the screen
- **Build in the background:** hide the Build window while it builds; progress shows in the main window

## New in 0.3.4

- **Smoother zoom:** the mouse wheel zooms around the point under the cursor, at the same pace on every wheel and touchpad

## New in 0.3.3

- **Clean asphalt:** tracks built with world maps no longer show brown-green dirt patches on the road, kerbs and pit lane. Rebuild your track to get the fix

## New in 0.3.2

- **Replays work on your own tracks:** the build moves the carrier's replay, TV and pit stop cameras and their trigger zones to the new track
- **Cameras tool (K):** see which cameras each trigger zone switches to, drag cameras freely and zones along the track, or let the editor calculate them for the current track

## New in 0.3.1

- **Load a track from the game:** New from template lists all F1 25 tracks (read-only). Besides centre line, heights and widths it can take over the pit lane, DRS and Straight Mode zones, the starting grid, kerbs, gravel and barrier distances, and the scenery as environment objects. Packages made from an original track are for your own use only
- **Better fit into the game world:** templates are rotated first and only scaled down if needed; the game world offset is set automatically
- **English first:** the editor now starts in English; German is still available under View → Language

## New in 0.3.0

- **Trace a track from an image:** load a map picture or paste a screenshot, measure the scale on its scale bar, click a few support points in driving direction, and the editor finds the track between them. It only takes over a lap that is complete, does not cross itself and drives no part twice
- **Scale track:** make the whole track larger or smaller by a factor, or bring it to a target length in metres (Edit menu, or the button under Properties → Road)
- **Combine tracks** (since 0.2.2): copy and paste track points between editor windows

**Unofficial fan project, not affiliated with EA, Codemasters, Formula One Group or the FIA. Contains no game files.**

## Download

`Mapeditor-0.7.1-win64.zip`: unpack the whole folder and start `Mapeditor.exe`. The program is not signed, so Windows may
show a warning.

## What you need

- Windows 10 or 11, 64-bit
- [F1 25 on Steam](https://store.steampowered.com/app/3059520/F1_25/), to build packages
- [Algarve International Circuit (Portimao) for F1 25](https://www.overtake.gg/downloads/algarve-international-circuit-portimao-for-f1-25.87333/) (`portimao.zip`), **version 1.0.0 or 1.0.2**, **not included**, as the base for building
- An installer, one of these:
  - **[Swofty Launcher](https://f1.swofty.net/) (recommended):** own track name in the menus, install and start from the editor. Modded play runs offline and without EA AntiCheat
  - [EGO GameDatabases Editor](https://apps.sztefek.eu/app/ego-gamedatabases-editor) 1.6.0 or newer, to install a track and activate it once

Drawing and checking tracks works without the game.

## Highlights

- Draw tracks from control points or segments, edit height, banking and cross-section
- Racing line, braking points, corners, sectors, DRS and Straight Mode zones
- Environment objects, hills and mountains
- Own ground and surroundings textures generated from your track
- Rule check before building, quick swap with backup for testing

## Known limitations

- Pit lane on the left of the track is tested through Swofty Launcher, not yet through the EGO installer.
- Lighting comes from the carrier track.
- Version 1.0.0 of the Portimão mod can crash on AMD graphics cards, which its version 1.0.2 fixes. Tracks built on 1.0.2 are tested in Time Trial and in Grand Prix with AI pit stops. Whether they run on AMD cards is not tested.
- Swofty Launcher: if you remove a track addon, start a new Grand Prix instead of Continue. A saved session on a track that is gone crashes the game.
- The 26-car option only adds the places to the track. The cars themselves need a grid addon, and tracks of the original game hold 24.
- Laps, fuel, tyres and AI times from the track are tested through Swofty Launcher, not yet through the EGO installer. The tyre choice is an estimate.
- Swofty Launcher: when you drive into the pits yourself (pit assist off), the game shows no gate to your pit crew. Under the EGO installer it did. The cause is not found yet.

Use offline and at your own risk. Back up your save data and game database first.

## Licence

GPL-3.0-only for this project's code, see `LICENSE`. The source code of this release is in this repository at tag `v0.7.1`.

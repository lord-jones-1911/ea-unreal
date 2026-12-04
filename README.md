# EA — a DayZ inspired prototype built in Unreal Engine 5.8

A solo project by Lord Jones (X: [@lord_jones_1911](https://x.com/lord_jones_1911)). EA is a playable Unreal Engine 5.8 environment of a real 1990s–2000s English housing estate in Ratby, Leicestershire.

The scene has a day/night cycle and no mains power, so every light stays off. Some houses are boarded up with steel security screens. Some houses can be entered.

## Approach

The houses are built from open data rather than from hand-placed guesses. Ordnance Survey building footprints and land-use mapping set the plan. Environment Agency 1 m LIDAR supplies the terrain and the roof heights. UK brick sizes — 215 × 102.5 × 65 mm, in 75 mm courses — are the ruler for windows and walls. Street-level imagery and aerial views are visual reference only.

Modelling and processing are done in Python and Blender. Unreal is driven entirely by Python editor scripts (import, material setup, placement, and verification) rather than by manual editor work.

## Scale

- About 160 modelled houses across ~10 streets
- Exterior detail upgrades for 137 buildings
- 22 houses with full empty interiors (UK uPVC windows with friction-stay hinges, working openers, and obscured glass in downstairs WCs)
- 128 houses with steel boarding
- A 21-asset UK street furniture and greenery kit, with 7,281 placements (about 2,000 fence bays, 57 gates, 95 unlit lamp posts, ~1,950 trees, ~1,500 bushes, ~1,200 grass patches), placed with zero clearance violations against houses and roads

## Pipeline

Installers verify the MD5 of every staged file. They refuse to run during Play-in-Editor. When a check fails, they stop and name the house. Each wave is idempotent. Every spawned actor is tagged, and each installer ships with a revert script. Every batch is checked against renders before it reaches the editor.

## Screenshots

**House exterior.** One of the estate's detached houses modelled from open data and real measurements: front-left, front-right, rear and close-up (Blender renders of the same mesh used in Unreal).

![House exterior: front-left, front-right, rear and close-up](images/house_exterior_renders.png)

**In-engine render.** A house with an attached garage.

![In-engine render of a house with attached garage](images/ue_house_garage_render.png)

**Reference markup.** Real-world photos traced in red (roof lines, windows, doors) to drive accurate modelling.

![Reference markup, front elevation](images/reference_markup_front.png)

![Reference markup, side elevation](images/reference_markup_side.png)

Reference photos are Google Street View imagery, used for visual reference only.

**Street furniture kit.** Contact sheet of the 21-asset kit.

![Street furniture kit contact sheet](images/street_furniture_kit.png)

**Empty interiors.** Cutaways of the ground floor and the first floor.

![Empty interior cutaways, ground floor and first floor](images/interior_cutaways.png)

**uPVC windows.** UK uPVC window details, seen from inside.

![UK uPVC window details seen from inside](images/upvc_window_detail.png)

## Tools

The full asset pack is not included in this repository.

[`tools/unreal/install_street_furniture.py`](tools/unreal/install_street_furniture.py) installs placement waves through the Unreal Python API. Run it in the editor with `--wave <name>` for one wave, or `--all` for every wave in the package.

[`tools/unreal/revert_street_furniture.py`](tools/unreal/revert_street_furniture.py) removes the actors those waves spawned.

## Tech

- Unreal Engine 5.8
- Visual Studio 2026
- Python
- Blender
- OS open data
- LIDAR (GDAL/rasterio)

## Status

Work in progress.

Copyright (c) 2026 Lord Jones. All rights reserved. See [LICENSE](LICENSE).

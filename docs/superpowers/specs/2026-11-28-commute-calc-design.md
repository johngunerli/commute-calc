# Commute Calc: Design

## Purpose

Rank places to live by how well they fit a commute to central Mahwah, NJ and personal weather preferences. The app runs locally as a small Python web app with one page.

## Places

- Candidate places are populated places in NJ, NY, PA, and CT whose rush-hour drive to Mahwah is within 90 minutes.
- The user's max-commute slider (a few minutes up to 90) narrows that list. Places over the slider never appear.
- Each place needs a climate station within range to be ranked. Places without one are counted in a "skipped, no climate data" note.

## Commute estimates

- **Offline (default):** straight-line distance to Mahwah × a road factor (1.3), converted to minutes using a speed model for off-peak and rush-hour periods. The page labels these rows as estimates with no traffic.
- **Google (optional):** if `GOOGLE_MAPS_API_KEY` is set in `.env`, the app calls the Distance Matrix API for places inside the current slider only, for a weekday rush departure (8:00 AM) and an off-peak departure (1:00 PM). Results are cached on disk for the day. A failed request keeps the offline estimate, and the row is marked estimated. Places outside the slider keep offline estimates for scoring.
## Weather data

- Each place blends NOAA 1991–2020 normals from its three nearest stations that have complete data (inverse-distance weighted): winter low, summer high, annual snowfall, and summer rain days.
- Summer rain days (Jun–Aug days with at least 0.01 in) stand in for humidity. NOAA normals do not include dew point.
- Blending avoids giving every town the same weather as its closest station. The data has only about 37 stations with complete normals near Mahwah, so the weather signal is coarse.
- Normals are fetched once by a build script and stored in a checked-in data file. The page does not call a weather API.

## Scoring

Weather is set by hand. No weather effect is modeled or invented by the app.

1. The user sets a preferred range per weather factor: winter low (°F), summer high (°F), annual snowfall (in), summer rain days. Either side can be left empty (for example, snow max 30 and no minimum). A factor with no range is ignored.
2. Drop places over the slider's rush-hour minutes. Places over 90 minutes never appear.
3. Commute: rush and off-peak minutes are scored 0–100 against the full 90-minute set (shorter is better).
4. Weather: a value inside its range scores 100. Outside it, the score falls linearly with the distance to the range, measured against how much that metric varies across the 90-minute set (a miss equal to the full spread scores 0).
5. Total score is the weighted average of the commute scores and the weather factors that have a range. Weights are importance sliders (defaults: rush 30, off-peak 10, winter low 20, summer high 20, snow 20, rain days 10).
6. State filter: checkboxes for NJ, NY, PA, and CT. Unchecked states are hidden. Scores are not affected, the same as the slider.
7. Strict switch (off by default): hide any place that falls outside any range the user set.
8. Scores use the full 90-minute set, so moving the slider or state filter does not reshuffle them.

The page shows a map and a ranked table. Each place is a dot on the map, colored by total score, with the Mahwah workplace marked. The table shows rank, place, county, rush, off-peak, winter low, summer high, snowfall, summer rain days, and total score. Values outside a set range are highlighted.

## Train access

- Stations: commuter rail and Amtrak stations from OpenStreetMap (NJ Transit, Metro-North, LIRR, Amtrak, Shore Line East). Built by `scripts/build_rail.py` into `data/rail_stations.csv` (407 stations).
- Per place: straight-line miles to the nearest of those stations, in any state (`data/rail.csv`).
- It is one range factor, like the weather ranges: set a max distance by hand, leave it empty for no limit, and use strict to hide places outside it.
- Limits: distance is straight-line, not walking or driving. PATH and subway are not included.

## Components

- **Place builder (script):** builds the place list with coordinates, offline drive estimates, and nearest climate station. Writes a checked-in data file.
- **Climate builder (script):** fetches NOAA normals and writes a data file.
- **Scoring module:** pure functions. Takes place rows, slider value, and weights; returns ranked rows. No I/O.
- **Drive-time provider:** offline estimator or Google Distance Matrix client, both behind one interface. Google results cached on disk.
- **Web app:** small Python API that serves the scores, plus one HTML page with the slider, weight inputs, and ranked table.

## Failure behavior

- No Google key: every drive time is the offline estimate, with a banner that says traffic is not included.
- Google request fails: that place keeps the offline estimate and the row is marked estimated. The first failed batch stops further Google requests, and Google is not tried again for 5 minutes, so a bad key does not slow every slider move. Results already cached for the day are still used.
- Place has no climate station in range: left out and counted in the "skipped" note.
- Slider cuts out every place: the table is empty and the page says to raise the max commute.
- Place data file missing: the page shows an error and no scores.

## Testing

- Score math on fixture data.
- Slider filter: places over 90 minutes or over the slider never appear.
- Changing weights changes the order.
- Google failure falls back to the estimate.
- Tests use fixture data and never call live APIs.

## Out of scope

- Transit routing.
- Weather-slowed routes (Google does not provide them).
- Accounts, saved searches, or a database.
- Forecasts. Scores use climate normals only.

## Open items

- Google Distance Matrix must be enabled on the key's project, and billing must be on for it to return results. Without that, the app stays on the offline estimate.

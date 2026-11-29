# Commute Calc: Design

## Purpose

Rank places to live by how well they fit a commute to central Mahwah, NJ and personal weather preferences. The app runs locally as a small Python web app with one page.

## Places

- Candidate places are populated places in NJ, NY, PA, and CT whose rush-hour drive to Mahwah is within 90 minutes.
- The user's max-commute slider (a few minutes up to 90) narrows that list. Places over the slider never appear.
- Each place needs a climate station within range to be ranked. Places without one are counted in a "skipped, no climate data" note.

## Commute estimates

- **Offline (default):** straight-line distance to Mahwah × a road factor (1.3), converted to minutes using a speed model for off-peak and rush-hour periods. The page labels these rows as estimates with no traffic.
- **Google (optional):** if `GOOGLE_MAPS_API_KEY` is set in `.env`, the app calls the Distance Matrix API for each place inside the 90-minute set, for a weekday rush departure (8:00 AM) and an off-peak departure (1:00 PM). Results are cached on disk. A failed request keeps the offline estimate, and the row is marked estimated.
- **Snow-day delay:** a model, not a Google value. Extra minutes on a snowy morning = off-peak minutes × a snow factor based on the place's annual snowfall. Longer drives and snowier places get a bigger penalty. This stays a model even when Google supplies drive times.

## Weather data

- Each place uses NOAA 1991–2020 normals from its nearest station: winter low, summer high, annual snowfall, and summer dew point.
- Normals are fetched once by a build script and stored in a checked-in data file. The page does not call a weather API.

## Scoring

1. Drop places over the slider's rush-hour minutes.
2. Score the remaining places from 0 to 100 against the full 90-minute set, so moving the slider does not reshuffle weather scores.
3. Lower is better for rush minutes, off-peak minutes, snowfall, summer dew point, and snow-day delay. Higher winter low is better. Lower summer high is better.
4. Default weights (editable on the page): rush 30, off-peak 10, snow-day delay 15, mild winter 15, cool summer 15, low snow 10, low humidity 5.

The page shows rank, place, county, rush, off-peak, snow-day delay, winter low, summer high, snowfall, dew point, and total score.

## Components

- **Place builder (script):** builds the place list with coordinates, offline drive estimates, and nearest climate station. Writes a checked-in data file.
- **Climate builder (script):** fetches NOAA normals and writes a data file.
- **Scoring module:** pure functions. Takes place rows, slider value, and weights; returns ranked rows. No I/O.
- **Drive-time provider:** offline estimator or Google Distance Matrix client, both behind one interface. Google results cached on disk.
- **Web app:** small Python API that serves the scores, plus one HTML page with the slider, weight inputs, and ranked table.

## Failure behavior

- No Google key: every drive time is the offline estimate, with a banner that says traffic is not included.
- Google request fails: that place keeps the offline estimate and the row is marked estimated.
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

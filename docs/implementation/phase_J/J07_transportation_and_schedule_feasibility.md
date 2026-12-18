# J07 transportation and schedule feasibility

## Routing and time windows

app/services/optimizer.py accepts directed duration_minutes. It never substitutes great-circle distance for a travel time. Optional existing Geoapify REST enrichment requires a managed request, key, provider authorization, explicit limit rule and WAYFARER_ROUTE_MATRIX=1. Default off. A single square matrix per eligible city uses up to nine distinct geocoded points and a credit reservation before dispatch. The [official example](https://apidocs.geoapify.com/how-to/place-discovery/ev-charging-stations) documents longitude then latitude, indexed cells and seconds. Round durations up to minutes. Missing legs remain unknown. No live validation.

Policy assumptions are 09:00 to 20:00 activity hours, 90 minutes after landing, 180 minutes before departure, 30 minutes for hotel transitions, one hour after an intercity transfer, a 13:00 to 14:00 meal break and 15 minutes of rest per stop. Overnight arrival dates block earlier days. Directional times, explicit slots, terminal-day buffers, check-in and checkout constrain visits. No fabricated slot or travel time. Unsupported time formats, time-zone changes and incomplete schedules require confirmation.

The optimizer considers a selected flight pair, road legs and activity circuits. No new transport shopping integration, public transit timetable solver, DST resolution or independently verified ticket slots. Intercity transitions remain provisional.

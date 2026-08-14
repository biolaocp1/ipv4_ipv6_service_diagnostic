# Geofence Mismatch Diagnostic

Replays reported geofence mismatches against raw GPS data, cached location state, and the
actual geofence polygons.

It independently tests three hypotheses:

1. **stale cached location**
   - event-time raw GPS is outside
   - cached point is inside
   - cache age exceeds the configured threshold

2. **coordinate precision loss**
   - full-precision raw point is outside
   - the app's rounded point moves onto/inside the boundary

3. **polygon-containment bug**
   - independent point-in-polygon oracle says outside
   - application containment logic says inside for the exact same raw coordinate

The included controlled reproduction contains one case for each mechanism plus a healthy
control.

Run:

```bash
python geofence_diag.py \
  --geofences geofences.json \
  --mismatches mismatches.json \
  --out diagnostic_output
pytest -q
```

## Production integration

For every reported mismatch capture:

- raw GPS latitude/longitude and timestamp
- location accuracy if available
- cached latitude/longitude and cache timestamp
- exact coordinates passed into containment
- precision/rounding applied by each layer
- geofence ID and exact polygon/version
- application's containment result
- location/geofence cache version
- coordinate reference system

Use an independently implemented geometry oracle for diagnosis rather than calling the
same containment function used in production; otherwise a shared implementation bug can
hide itself.

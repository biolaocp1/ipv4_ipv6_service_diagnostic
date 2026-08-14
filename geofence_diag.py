
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import List, Tuple


Point = Tuple[float, float]  # (lat, lon)


@dataclass
class Geofence:
    geofence_id: str
    polygon: List[Point]


@dataclass
class LocationSample:
    mismatch_id: str
    geofence_id: str
    reported_inside: bool
    event_ts: int
    raw_lat: float
    raw_lon: float
    cached_lat: float
    cached_lon: float
    cached_ts: int
    app_precision_decimals: int = 6
    app_polygon_mode: str = "correct"  # correct | bbox_bug


def point_in_polygon(lat: float, lon: float, polygon: List[Point]) -> bool:
    """
    Independent ray-casting oracle.
    Boundary points are treated as inside.
    Coordinates use x=lon, y=lat.
    """
    x, y = lon, lat
    inside = False
    n = len(polygon)

    def on_segment(px, py, ax, ay, bx, by, eps=1e-12):
        cross = (px-ax)*(by-ay) - (py-ay)*(bx-ax)
        if abs(cross) > eps:
            return False
        dot = (px-ax)*(px-bx) + (py-ay)*(py-by)
        return dot <= eps

    for i in range(n):
        lat1, lon1 = polygon[i]
        lat2, lon2 = polygon[(i+1) % n]
        x1, y1 = lon1, lat1
        x2, y2 = lon2, lat2

        if on_segment(x, y, x1, y1, x2, y2):
            return True

        intersects = ((y1 > y) != (y2 > y)) and (
            x < (x2-x1) * (y-y1) / ((y2-y1) or 1e-30) + x1
        )
        if intersects:
            inside = not inside

    return inside


def app_contains(lat: float, lon: float, fence: Geofence, mode: str) -> bool:
    if mode == "correct":
        return point_in_polygon(lat, lon, fence.polygon)

    if mode == "bbox_bug":
        # Typical implementation error: use the polygon bounding box as containment.
        lats = [p[0] for p in fence.polygon]
        lons = [p[1] for p in fence.polygon]
        return min(lats) <= lat <= max(lats) and min(lons) <= lon <= max(lons)

    raise ValueError(f"unknown app_polygon_mode={mode}")


def analyze(sample: LocationSample, fence: Geofence, stale_threshold_s: int = 60) -> dict:
    raw_inside = point_in_polygon(sample.raw_lat, sample.raw_lon, fence.polygon)
    cached_inside = point_in_polygon(sample.cached_lat, sample.cached_lon, fence.polygon)

    rounded_raw = (
        round(sample.raw_lat, sample.app_precision_decimals),
        round(sample.raw_lon, sample.app_precision_decimals),
    )
    rounded_inside = point_in_polygon(rounded_raw[0], rounded_raw[1], fence.polygon)

    app_on_raw = app_contains(sample.raw_lat, sample.raw_lon, fence, sample.app_polygon_mode)
    app_on_cached = app_contains(sample.cached_lat, sample.cached_lon, fence, sample.app_polygon_mode)

    cache_age_s = sample.event_ts - sample.cached_ts
    stale = cache_age_s > stale_threshold_s

    cause = "unresolved"
    evidence = []

    # Cause 1: stale cache explains why app said inside while current/raw GPS says outside.
    if (
        sample.reported_inside
        and not raw_inside
        and cached_inside
        and stale
        and app_on_cached
    ):
        cause = "stale_cached_location"
        evidence = [
            f"raw_location_inside={raw_inside}",
            f"cached_location_inside={cached_inside}",
            f"cache_age_seconds={cache_age_s}>{stale_threshold_s}",
            "the stale cached point is inside while the event-time raw GPS point is outside",
        ]

    # Cause 2: precision reduction flips containment.
    elif (
        sample.reported_inside
        and not raw_inside
        and rounded_inside
    ):
        cause = "coordinate_precision_loss"
        evidence = [
            f"full_precision_inside={raw_inside}",
            f"rounded_to_{sample.app_precision_decimals}_decimals_inside={rounded_inside}",
            f"rounded_point={rounded_raw}",
            "rounding moved the point across the geofence boundary",
        ]

    # Cause 3: polygon implementation disagrees with independent oracle on same raw point.
    elif (
        sample.reported_inside
        and not raw_inside
        and app_on_raw
    ):
        cause = "polygon_containment_bug"
        evidence = [
            f"independent_oracle_inside={raw_inside}",
            f"application_algorithm_inside={app_on_raw}",
            f"application_mode={sample.app_polygon_mode}",
            "the same raw coordinates produce different containment results",
        ]

    elif sample.reported_inside == raw_inside:
        cause = "no_mismatch_reproduced"
        evidence = [
            f"reported_inside={sample.reported_inside}",
            f"oracle_inside={raw_inside}",
        ]

    else:
        evidence = [
            f"reported_inside={sample.reported_inside}",
            f"raw_oracle_inside={raw_inside}",
            f"cached_oracle_inside={cached_inside}",
            f"rounded_oracle_inside={rounded_inside}",
            f"application_raw_inside={app_on_raw}",
        ]

    return {
        "mismatch_id": sample.mismatch_id,
        "geofence_id": sample.geofence_id,
        "reported_inside": sample.reported_inside,
        "raw_point": [sample.raw_lat, sample.raw_lon],
        "cached_point": [sample.cached_lat, sample.cached_lon],
        "cache_age_seconds": cache_age_s,
        "raw_oracle_inside": raw_inside,
        "cached_oracle_inside": cached_inside,
        "rounded_raw_point": list(rounded_raw),
        "rounded_oracle_inside": rounded_inside,
        "application_raw_inside": app_on_raw,
        "application_cached_inside": app_on_cached,
        "isolated_cause": cause,
        "evidence": evidence,
    }


def main():
    p = argparse.ArgumentParser(description="Replay geofence mismatches and isolate stale-cache, precision, or polygon causes.")
    p.add_argument("--geofences", type=Path, required=True)
    p.add_argument("--mismatches", type=Path, required=True)
    p.add_argument("--out", type=Path, default=Path("diagnostic_output"))
    p.add_argument("--stale-threshold-seconds", type=int, default=60)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    fences = {
        x["geofence_id"]: Geofence(
            x["geofence_id"],
            [tuple(p) for p in x["polygon"]],
        )
        for x in json.loads(args.geofences.read_text())
    }
    samples = [LocationSample(**x) for x in json.loads(args.mismatches.read_text())]

    results = [
        analyze(s, fences[s.geofence_id], args.stale_threshold_seconds)
        for s in samples
    ]

    counts = {}
    for r in results:
        counts[r["isolated_cause"]] = counts.get(r["isolated_cause"], 0) + 1

    report = {
        "mismatches_analyzed": len(results),
        "cause_counts": counts,
        "results": results,
    }

    (args.out/"report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

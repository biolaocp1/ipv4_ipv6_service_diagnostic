
from geofence_diag import Geofence, LocationSample, analyze

SQUARE = Geofence("square", [
    (0.0,0.0),(0.0,1.0),(1.0,1.0),(1.0,0.0)
])

CONCAVE = Geofence("concave", [
    (0.0,0.0),(0.0,2.0),(1.0,2.0),(1.0,1.0),(2.0,1.0),(2.0,0.0)
])

def test_stale_cache_attribution():
    s=LocationSample("m1","square",True,1000,1.2,0.5,0.5,0.5,800,6,"correct")
    r=analyze(s,SQUARE,60)
    assert r["isolated_cause"]=="stale_cached_location"

def test_precision_loss_attribution():
    # Full precision is just outside x/lon=1.0; rounding to 3 decimals moves it onto boundary.
    s=LocationSample("m2","square",True,1000,0.5,1.0004,0.5,1.0004,995,3,"correct")
    r=analyze(s,SQUARE,60)
    assert r["isolated_cause"]=="coordinate_precision_loss"

def test_polygon_bug_attribution():
    # Point is inside concave polygon's bounding box but inside the missing notch.
    s=LocationSample("m3","concave",True,1000,1.5,1.5,1.5,1.5,995,6,"bbox_bug")
    r=analyze(s,CONCAVE,60)
    assert r["isolated_cause"]=="polygon_containment_bug"

def test_healthy_case():
    s=LocationSample("m4","square",True,1000,0.5,0.5,0.5,0.5,995,6,"correct")
    r=analyze(s,SQUARE,60)
    assert r["isolated_cause"]=="no_mismatch_reproduced"

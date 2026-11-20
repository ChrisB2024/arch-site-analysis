"""Where a run can find data (spec §5.2): the data area.

A run reads its boundary plus READ_MARGIN_M (spec §8 step 3), and `layers.read` refuses a
site whose read area leaves the snapshot's extent (`out_of_snapshot`). So the area a
student may draw in is the coverage region, within the snapshot's extent shrunk by that
margin. The API checks new projects against it and publishes it for the map, so a site
the snapshot can't serve is refused when it is drawn, not after a run.

Kept apart from `layers` so the API can use it without importing the raster stack.
"""

import shapely
from shapely.geometry import MultiPolygon, Polygon

from sitekit.crs import Frame
from sitekit.sources.snapshot import Snapshot

READ_MARGIN_M = 50.0  # spec §8 step 3: a run reads the boundary plus this much
SLACK_M = 1.0  # rounding room between this check and the one in `layers.read`
DENSIFY_DEG = 0.0005  # ~50 m: lets the extent's edges follow their true curve in UTM


def data_area(snapshot: Snapshot) -> Polygon | MultiPolygon:
    """The coverage region, within the snapshot's extent less READ_MARGIN_M (+ slack)."""
    x0, y0, x1, y1 = snapshot.bbox
    frame = Frame.at((x0 + x1) / 2, (y0 + y1) / 2)
    # The extent's edges are lines of constant lon/lat, which curve slightly in UTM:
    # densify first, so the shrunk shape stays inside the true extent on large snapshots.
    extent = frame.from_lonlat(shapely.segmentize(shapely.box(x0, y0, x1, y1), DENSIFY_DEG))
    inner = extent.buffer(-(READ_MARGIN_M + SLACK_M), join_style="mitre")
    area = snapshot.coverage().intersection(frame.to_lonlat(inner))
    if isinstance(area, Polygon | MultiPolygon):
        return area
    # A bare GeometryCollection (lines or points from touching edges): keep the areas only.
    polygons = [g for g in getattr(area, "geoms", []) if isinstance(g, Polygon) and not g.is_empty]
    return MultiPolygon(polygons) if polygons else Polygon()

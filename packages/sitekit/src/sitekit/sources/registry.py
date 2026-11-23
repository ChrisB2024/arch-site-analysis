"""Pinned sources (spec §7). Bumping a version here means a new snapshot version."""

from dataclasses import dataclass


@dataclass(frozen=True)
class SourceSpec:
    id: str
    name: str
    version: str
    license: str
    attribution: str  # base credit; Overture layers append the upstream datasets actually used
    url: str


OVERTURE_RELEASE = "2026-10-21.0"
OVERTURE_STAC = "https://stac.overturemaps.org"

# USGS 3DEP 1 m: newest lidar project covering Newark (published 2026-09-17).
USGS_3DEP_PROJECT = "NJ_NE6County_B23"
USGS_TNM_API = "https://tnmaccess.nationalmap.gov/api/v1/products"

NJ_PARCELS_LAYER = (
    "https://services2.arcgis.com/XVOqAjTOJ5P6ngMu/arcgis/rest/services/"
    "Parcels_Composite_NJ_WM/FeatureServer/0"
)
TIGER_COUNTIES_LAYER = (
    "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer/1"
)
COVERAGE_COUNTY_GEOIDS = ("34013", "34017")  # Essex, Hudson (spec §1)

SOURCES: dict[str, SourceSpec] = {
    s.id: s
    for s in (
        SourceSpec(
            id="overture-buildings",
            name="Overture Maps buildings",
            version=OVERTURE_RELEASE,
            license="ODbL-1.0",
            attribution="© Overture Maps Foundation",
            url=f"{OVERTURE_STAC}/{OVERTURE_RELEASE}/buildings/building/collection.json",
        ),
        SourceSpec(
            id="overture-transportation",
            name="Overture Maps transportation segments",
            version=OVERTURE_RELEASE,
            license="ODbL-1.0",
            attribution="© Overture Maps Foundation",
            url=f"{OVERTURE_STAC}/{OVERTURE_RELEASE}/transportation/segment/collection.json",
        ),
        SourceSpec(
            id="usgs-3dep-1m",
            name="USGS 3D Elevation Program, 1 m DEM",
            version=USGS_3DEP_PROJECT,
            license="public domain",
            attribution="U.S. Geological Survey, 3D Elevation Program",
            url=USGS_TNM_API,
        ),
        SourceSpec(
            id="usgs-3dep-lpc",
            name="USGS 3D Elevation Program, lidar point cloud",
            version=USGS_3DEP_PROJECT,
            license="public domain",
            attribution="U.S. Geological Survey, 3D Elevation Program",
            url=USGS_TNM_API,
        ),
        SourceSpec(
            id="nj-modiv-parcels",
            name="NJ Parcels and MOD-IV Composite",
            version="",  # filled at build time from the layer's last edit date
            license="NJOGIS terms of use",  # still to verify (spec §7)
            attribution="NJ Office of GIS (NJOGIS); county tax boards; NJ Division of Taxation",
            url=NJ_PARCELS_LAYER,
        ),
        SourceSpec(
            id="tiger-counties",
            name="US Census TIGERweb counties",
            version="",  # filled at build time from the layer's vintage
            license="public domain",
            attribution="U.S. Census Bureau, TIGER/Line",
            url=TIGER_COUNTIES_LAYER,
        ),
    )
}

# Spec S10: no personal data from tax records enters a snapshot. Request only these fields.
PARCEL_FIELDS = (
    "PAMS_PIN",
    "PCL_MUN",
    "MUN_NAME",
    "PCLBLOCK",
    "PCLLOT",
    "PCLQCODE",
    "PROP_CLASS",
    "PROP_USE",
    "PROP_LOC",  # the parcel's own street address: public, and not about a person
    "FAC_NAME",
    "BLDG_CLASS",
    "BLDG_DESC",
    "LAND_DESC",
    "CALC_ACRE",
    "LAND_VAL",
    "IMPRVT_VAL",
    "NET_VALUE",
    "YR_CONSTR",
    "DWELL",
    "COMM_DWELL",
    "SALE_PRICE",
    "DEED_DATE",
)
# Owner identity and owner mailing address. Never requested, never written, even if returned.
PARCEL_PERSONAL_FIELDS = frozenset(
    {
        "OWNER_NAME",
        "ST_ADDRESS",
        "CITY_STATE",
        "ZIP_CODE",
        "ZIP5",
        "ZIP_PLUS4",
        "DEED_BOOK",
        "DEED_PAGE",
    }
)

# Spec S8: snapshot builds may only contact these hosts.
ALLOWED_HOSTS = frozenset(
    {
        "stac.overturemaps.org",
        "overturemaps-us-west-2.s3.us-west-2.amazonaws.com",
        "tnmaccess.nationalmap.gov",
        "prd-tnm.s3.amazonaws.com",
        "services2.arcgis.com",
        "tigerweb.geo.census.gov",
    }
)

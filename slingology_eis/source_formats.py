"""Log format identifiers, import paths and research families."""
from typing import NamedTuple, Optional


class SourceFormat(NamedTuple):
    via: str
    family: str
    label: str


FORMATS = {
    "g3x_direct": SourceFormat("sd_card", "G3X", "G3X"),
    "garmin_pilot": SourceFormat("garmin_pilot", "G3X", "Garmin Pilot"),
    "axis": SourceFormat("axis", "AXIS", "AXIS card"),
    "aircraft_log": SourceFormat("aircraft_log", "AXIS", "Aircraft log"),
    "dynon": SourceFormat("dynon", "Dynon", "Dynon SkyView"),
    "unknown": SourceFormat("unknown", "Unknown", "Unknown"),
}
VIA_FORMAT = {fmt.via: key for key, fmt in FORMATS.items()}
SOURCE_FAMILIES = tuple(dict.fromkeys(fmt.family for fmt in FORMATS.values()))


def source_label(source_format: Optional[str]) -> str:
    """Research and investigation family, independent of export path."""
    return FORMATS.get(source_format or "", FORMATS["unknown"]).family

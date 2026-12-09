"""Normalized map coordinates shared by the engine and browser."""

import json
from pathlib import Path


LAYOUT_PATH = Path(__file__).parent / "static" / "data" / "airport-layout.json"
with LAYOUT_PATH.open(encoding="utf-8") as layout_file:
    AIRPORT_LAYOUT = json.load(layout_file)

MAP_WIDTH = float(AIRPORT_LAYOUT["image"]["mapWidth"])
MAP_HEIGHT = MAP_WIDTH * AIRPORT_LAYOUT["image"]["height"] / AIRPORT_LAYOUT["image"]["width"]


def airport_point(name, index=0, lane=None):
    """Convert an airport-layout coordinate to the SVG's proportional viewBox."""
    location = AIRPORT_LAYOUT[name]
    if lane is not None:
        location = location[lane]
    if (
        isinstance(location, list)
        and len(location) == 2
        and all(isinstance(value, (int, float)) for value in location)
    ):
        x, y = location
    elif isinstance(location, list):
        x, y = location[index % len(location)]
    elif "leftOrigin" in location:
        columns = location["columnsPerSide"]
        row, position = divmod(index, columns * 2)
        if position < columns:
            origin_x, origin_y = location["leftOrigin"]
            column = position
        else:
            origin_x, origin_y = location["rightOrigin"]
            column = position - columns
        x = origin_x + column * location["columnStep"]
        y = origin_y + row * location["rowStep"]
    elif "origin" in location:
        columns = location["columns"]
        origin_x, origin_y = location["origin"]
        step_x, step_y = location["step"]
        x = origin_x + (index % columns) * step_x
        y = origin_y + (index // columns) * step_y
    elif "center" in location:
        columns = location["columns"]
        row, column = divmod(index, columns)
        center_x, center_y = location["center"]
        row_size = columns
        x = center_x + (column - (row_size - 1) / 2) * location["columnStep"]
        y = center_y + (row - 0) * location["rowStep"]
    else:
        x, y = location
    return round(x * MAP_WIDTH, 2), round(y * MAP_HEIGHT, 2)

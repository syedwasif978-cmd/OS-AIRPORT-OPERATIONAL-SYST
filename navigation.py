"""Orthogonal passenger navigation over walkable regions of the airport map."""

from functools import lru_cache
from heapq import heappop, heappush
from math import ceil, floor, hypot

from airport_layout import AIRPORT_LAYOUT, MAP_HEIGHT, MAP_WIDTH


_NAVIGATION = AIRPORT_LAYOUT["navigation"]
_GRID_SIZE = float(_NAVIGATION["gridSize"])
_WALKABLE_REGIONS = tuple(
    tuple(float(value) for value in region["bounds"])
    for region in _NAVIGATION["walkableRegions"]
)
_RESTRICTED_AREAS = tuple(
    (area["name"], tuple(float(value) for value in area["bounds"]))
    for area in _NAVIGATION["restrictedAreas"]
)
_EPSILON = 1e-7
_CLEARANCE = 4.0
_QUEUE_SLOT_SPACING = 6.0


class NavigationError(ValueError):
    """Raised when a destination cannot be reached without crossing a restricted area."""


def _point_walkable(point):
    x, y = point
    in_walkable_region = any(
        left - _EPSILON <= x <= right + _EPSILON
        and top - _EPSILON <= y <= bottom + _EPSILON
        for left, top, right, bottom in _WALKABLE_REGIONS
    )
    if not in_walkable_region:
        return False
    return not any(
        left - _CLEARANCE - _EPSILON <= x <= right + _CLEARANCE + _EPSILON
        and top - _CLEARANCE - _EPSILON <= y <= bottom + _CLEARANCE + _EPSILON
        for _, (left, top, right, bottom) in _RESTRICTED_AREAS
    )


def _segment_walkable(start, end):
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    if abs(dx) > _EPSILON and abs(dy) > _EPSILON:
        return False
    distance = abs(dx) + abs(dy)
    sample_count = max(1, ceil(distance / 2.5))
    for index in range(sample_count + 1):
        fraction = index / sample_count
        point = (start[0] + dx * fraction, start[1] + dy * fraction)
        if not _point_walkable(point):
            return False
    return True


def _build_graph():
    nodes = set()
    max_x = int(MAP_WIDTH // _GRID_SIZE) * int(_GRID_SIZE)
    max_y = int(MAP_HEIGHT // _GRID_SIZE) * int(_GRID_SIZE)
    step = int(_GRID_SIZE)
    for y in range(0, max_y + 1, step):
        for x in range(0, max_x + 1, step):
            point = (float(x), float(y))
            if _point_walkable(point):
                nodes.add(point)

    graph = {node: [] for node in nodes}
    for x, y in nodes:
        for neighbor in ((x + _GRID_SIZE, y), (x, y + _GRID_SIZE)):
            if neighbor in nodes and _segment_walkable((x, y), neighbor):
                distance = _GRID_SIZE
                graph[(x, y)].append((neighbor, distance))
                graph[neighbor].append(((x, y), distance))
    return graph


_GRAPH = _build_graph()


def _connector_options(point):
    x, y = point
    step = _GRID_SIZE
    base_x = floor(x / step) * step
    base_y = floor(y / step) * step
    options = {}
    for grid_x in range(int(base_x - 2 * step), int(base_x + 3 * step), int(step)):
        for grid_y in range(int(base_y - 2 * step), int(base_y + 3 * step), int(step)):
            node = (float(grid_x), float(grid_y))
            if node not in _GRAPH:
                continue
            elbows = ((node[0], y), (x, node[1]))
            for elbow in elbows:
                if not _segment_walkable(point, elbow):
                    continue
                if not _segment_walkable(elbow, node):
                    continue
                chain = [point]
                if elbow != point and elbow != node:
                    chain.append(elbow)
                if chain[-1] != node:
                    chain.append(node)
                distance = sum(
                    abs(right[0] - left[0]) + abs(right[1] - left[1])
                    for left, right in zip(chain, chain[1:])
                )
                previous = options.get(node)
                if previous is None or distance < previous[0]:
                    options[node] = (distance, chain)
    return options


def _simplify_route(points):
    simplified = []
    for point in points:
        if simplified and point == simplified[-1]:
            continue
        while len(simplified) >= 2:
            previous, current = simplified[-2:]
            if (
                abs(previous[0] - current[0]) <= _EPSILON
                and abs(current[0] - point[0]) <= _EPSILON
            ) or (
                abs(previous[1] - current[1]) <= _EPSILON
                and abs(current[1] - point[1]) <= _EPSILON
            ):
                simplified.pop()
            else:
                break
        simplified.append(point)
    return simplified


@lru_cache(maxsize=512)
def _plan_route_cached(start, destination):
    if not _point_walkable(start):
        raise NavigationError(f"Passenger starts outside a walkable airport area: {start}.")
    if not _point_walkable(destination):
        raise NavigationError(
            f"Passenger destination is restricted or outside the map: {destination}."
        )
    if start == destination:
        return (start,)

    starts = _connector_options(start)
    goals = _connector_options(destination)
    if not starts or not goals:
        raise NavigationError(
            f"No airport walkway connects {start} to {destination}."
        )

    distances = {}
    previous = {}
    start_chains = {}
    queue = []
    for node, (distance, chain) in starts.items():
        if distance < distances.get(node, float("inf")):
            distances[node] = distance
            start_chains[node] = chain
            heappush(queue, (distance, node))

    best_goal = None
    best_total = float("inf")
    while queue:
        distance, node = heappop(queue)
        if distance != distances.get(node):
            continue
        if distance >= best_total:
            break
        goal = goals.get(node)
        if goal is not None and distance + goal[0] < best_total:
            best_total = distance + goal[0]
            best_goal = node
        for neighbor, edge_cost in _GRAPH[node]:
            candidate = distance + edge_cost
            if candidate < distances.get(neighbor, float("inf")):
                distances[neighbor] = candidate
                previous[neighbor] = node
                heappush(queue, (candidate, neighbor))

    if best_goal is None:
        raise NavigationError(
            f"No connected airport walkway connects {start} to {destination}."
        )

    grid_route = [best_goal]
    while grid_route[-1] not in start_chains:
        grid_route.append(previous[grid_route[-1]])
    grid_route.reverse()
    route = list(start_chains[grid_route[0]])
    route.extend(grid_route[1:])
    route.extend(list(reversed(goals[best_goal][1]))[1:])
    route = _simplify_route(route)
    validate_route(route)
    return tuple(route)


def plan_route(start, destination):
    """Return a fixed, obstacle-checked sequence of horizontal and vertical waypoints."""
    normalized_start = (round(float(start[0]), 2), round(float(start[1]), 2))
    normalized_destination = (
        round(float(destination[0]), 2),
        round(float(destination[1]), 2),
    )
    return list(_plan_route_cached(normalized_start, normalized_destination))


def safe_standing_point(point, region_name, reserved_points=()):
    """Keep an assigned queue slot unless it intersects an obstacle or another occupant."""
    normalized = (round(float(point[0]), 2), round(float(point[1]), 2))
    region = next(
        (
            tuple(float(value) for value in item["bounds"])
            for item in _NAVIGATION["walkableRegions"]
            if item["name"] == region_name
        ),
        None,
    )
    if region is None:
        raise NavigationError(f"Unknown standing-position region: {region_name}.")
    reserved = tuple(
        (float(position[0]), float(position[1])) for position in reserved_points
    )

    def available(candidate):
        x, y = candidate
        left, top, right, bottom = region
        return (
            left <= x <= right
            and top <= y <= bottom
            and _point_walkable(candidate)
            and all(
                hypot(x - other_x, y - other_y) >= _QUEUE_SLOT_SPACING
                for other_x, other_y in reserved
            )
        )

    if available(normalized):
        return normalized

    step = _GRID_SIZE
    base_x = floor(normalized[0] / step) * step
    base_y = floor(normalized[1] / step) * step
    candidates = []
    search_radius = 60
    for offset_x in range(-search_radius, search_radius + int(step), int(step)):
        for offset_y in range(-search_radius, search_radius + int(step), int(step)):
            candidate = (
                round(base_x + offset_x, 2),
                round(base_y + offset_y, 2),
            )
            if available(candidate):
                candidates.append(candidate)
    if not candidates:
        raise NavigationError(
            f"No clear standing position is available near {normalized} in {region_name}."
        )
    return min(
        candidates,
        key=lambda candidate: (
            hypot(candidate[0] - normalized[0], candidate[1] - normalized[1]),
            candidate[1],
            candidate[0],
        ),
    )


def validate_route(waypoints):
    """Reject diagonal, disconnected, or restricted-area movement segments."""
    if not waypoints:
        raise NavigationError("A passenger route must contain at least one waypoint.")
    normalized = [(float(point[0]), float(point[1])) for point in waypoints]
    for point in normalized:
        if not _point_walkable(point):
            raise NavigationError(f"Passenger waypoint is not walkable: {point}.")
    for start, destination in zip(normalized, normalized[1:]):
        if abs(start[0] - destination[0]) > _EPSILON and abs(start[1] - destination[1]) > _EPSILON:
            raise NavigationError(
                f"Diagonal passenger movement is not allowed: {start} to {destination}."
            )
        if not _segment_walkable(start, destination):
            blocked = next(
                (
                    name
                    for name, bounds in _RESTRICTED_AREAS
                    if _segment_intersects_bounds(start, destination, bounds)
                ),
                "non-walkable floor",
            )
            raise NavigationError(
                f"Passenger path from {start} to {destination} crosses {blocked}."
            )
    return True


def _segment_intersects_bounds(start, end, bounds):
    left, top, right, bottom = bounds
    if abs(start[1] - end[1]) <= _EPSILON:
        return (
            top - _EPSILON <= start[1] <= bottom + _EPSILON
            and max(min(start[0], end[0]), left) <= min(max(start[0], end[0]), right)
        )
    return (
        left - _EPSILON <= start[0] <= right + _EPSILON
        and max(min(start[1], end[1]), top) <= min(max(start[1], end[1]), bottom)
    )


def direction_between(start, destination):
    """Return the cardinal direction for one orthogonal segment."""
    dx = destination[0] - start[0]
    dy = destination[1] - start[1]
    if abs(dx) > _EPSILON and abs(dy) > _EPSILON:
        raise NavigationError(
            f"Diagonal passenger movement is not allowed: {start} to {destination}."
        )
    if dx > _EPSILON:
        return "RIGHT"
    if dx < -_EPSILON:
        return "LEFT"
    if dy > _EPSILON:
        return "DOWN"
    if dy < -_EPSILON:
        return "UP"
    return None


def movement_instruction(passenger):
    """Expose the authoritative route and current segment to snapshots and diagnostics."""
    waypoints = passenger["movement_waypoints"]
    index = passenger["movement_waypoint_index"]
    current = (passenger["x"], passenger["y"])
    next_waypoint = waypoints[index] if index < len(waypoints) else None
    direction = (
        direction_between(current, next_waypoint)
        if next_waypoint is not None
        else None
    )
    passenger["movement_direction"] = direction
    return {
        "passenger_id": passenger["id"],
        "route_id": passenger["movement_route_id"],
        "current_position": [round(passenger["x"], 2), round(passenger["y"], 2)],
        "destination": [passenger["target_x"], passenger["target_y"]],
        "waypoints": [list(point) for point in waypoints],
        "waypoint_index": index,
        "speed": passenger["movement_speed"],
        "direction": direction,
        "status": passenger["movement_state"],
    }

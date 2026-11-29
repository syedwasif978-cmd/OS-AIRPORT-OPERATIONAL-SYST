LANE_PRIORITY = {"CREW": 0, "BUSINESS": 1, "ECONOMY": 2}


def effective_priority(passenger, current_time, aging_interval=5.0):
    """Apply aging so a passenger's effective priority improves while waiting."""
    wait_time = max(
        0.0,
        current_time - passenger.get("ready_since", passenger["arrival_time"]),
    )
    aging_steps = int(wait_time // aging_interval) if aging_interval > 0 else 0
    return LANE_PRIORITY[passenger["passenger_class"]] - aging_steps


def select_next(ready_queue, current_time, aging_interval=5.0):
    for passenger in ready_queue:
        passenger["effective_priority"] = effective_priority(
            passenger, current_time, aging_interval
        )
    return min(
        ready_queue,
        key=lambda passenger: (
            passenger["effective_priority"],
            passenger.get("ready_since", passenger["arrival_time"]),
            passenger["sequence"],
        ),
        default=None,
    )


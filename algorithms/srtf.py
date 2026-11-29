def select_next(ready_queue, current_time):
    """Return the ready job with the least remaining service time."""
    return min(
        ready_queue,
        key=lambda job: (
            job["remaining_time"],
            job["arrival_time"],
            job["sequence"],
        ),
        default=None,
    )


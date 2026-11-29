def select_next(ready_queue, current_time):
    """Return the ready job with the shortest original service time."""
    return min(
        ready_queue,
        key=lambda job: (job["service_time"], job["arrival_time"], job["sequence"]),
        default=None,
    )


def select_next(ready_queue, current_time):
    """Return the earliest arrived ready job, breaking ties by creation order."""
    return min(
        ready_queue,
        key=lambda job: (job["arrival_time"], job["sequence"]),
        default=None,
    )


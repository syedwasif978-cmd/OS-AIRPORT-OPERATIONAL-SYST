def select_next(ready_queue, current_time):
    """Select the highest-priority ready job; lower numbers mean higher priority."""
    return min(
        ready_queue,
        key=lambda job: (
            job.get("effective_priority", job.get("priority", 0)),
            job["arrival_time"],
            job["sequence"],
        ),
        default=None,
    )

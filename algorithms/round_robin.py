def select_next(ready_queue, current_time):
    """Select the head of the stable ready queue."""
    return min(
        ready_queue,
        key=lambda job: (job.get("ready_since", job["arrival_time"]), job["sequence"]),
        default=None,
    )


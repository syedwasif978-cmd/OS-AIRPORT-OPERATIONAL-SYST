def select_next(ready_queue, current_time):
    """Select the highest response-ratio job, with stable arrival-order ties."""
    def response_ratio(job):
        wait = max(0.0, current_time - job.get("ready_since", job["arrival_time"]))
        return (wait + job["remaining_time"]) / max(job["remaining_time"], 0.001)

    return max(
        ready_queue,
        key=lambda job: (
            response_ratio(job),
            -job["arrival_time"],
            -job["sequence"],
        ),
        default=None,
    )


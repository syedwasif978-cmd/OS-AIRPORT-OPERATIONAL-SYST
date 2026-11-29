def average(values):
    return sum(values) / len(values) if values else 0.0


def passenger_metrics(passengers, completed_only=False):
    records = passengers
    if completed_only:
        records = [person for person in passengers if person.get("completion_time") is not None]
    waiting = [person.get("waiting_time", 0.0) or 0.0 for person in records]
    turnaround = [person.get("turnaround_time", 0.0) or 0.0 for person in records]
    response = [person.get("response_time", 0.0) or 0.0 for person in records]
    return {
        "average_waiting_time": round(average(waiting), 2),
        "average_turnaround_time": round(average(turnaround), 2),
        "average_response_time": round(average(response), 2),
    }


def run_schedule(workload, selector, algorithm_name, quantum=2.5):
    """Run a deterministic single-counter schedule for the comparison endpoint."""
    jobs = []
    for source in workload:
        jobs.append(
            {
                **source,
                "remaining_time": source["service_time"],
                "waiting_time": 0.0,
                "response_time": None,
                "completion_time": None,
                "ready_since": source["arrival_time"],
                "sequence": source["sequence"],
            }
        )

    time = 0.0
    active = None
    quantum_left = quantum
    completed = 0
    epsilon = 1e-8
    while completed < len(jobs):
        for job in jobs:
            if (
                job["completion_time"] is None
                and job["arrival_time"] <= time + epsilon
                and job["ready_since"] is None
            ):
                job["ready_since"] = job["arrival_time"]

        ready = [
            job
            for job in jobs
            if job["completion_time"] is None
            and job is not active
            and job["arrival_time"] <= time + epsilon
        ]
        if active is not None and algorithm_name in ("SRTF", "Priority"):
            candidates = ready + [active]
            selected = selector(candidates, time)
            if selected is not active:
                active["ready_since"] = time
                ready.append(active)
                active = None

        if active is None:
            active = selector(ready, time)
            if active is None:
                next_arrival = min(
                    (
                        job["arrival_time"]
                        for job in jobs
                        if job["completion_time"] is None
                    ),
                    default=time + 1,
                )
                time = max(time + 0.01, next_arrival)
                continue
            active["waiting_time"] += max(0.0, time - active["ready_since"])
            active["ready_since"] = None
            if active["response_time"] is None:
                active["response_time"] = time - active["arrival_time"]
            quantum_left = quantum

        step = min(0.05, active["remaining_time"])
        if algorithm_name == "RR":
            step = min(step, quantum_left)
        active["remaining_time"] -= step
        time += step
        if algorithm_name == "RR":
            quantum_left -= step

        if active["remaining_time"] <= epsilon:
            active["remaining_time"] = 0.0
            active["completion_time"] = time
            active["turnaround_time"] = time - active["arrival_time"]
            completed += 1
            active = None
        elif algorithm_name == "RR" and quantum_left <= epsilon:
            active["ready_since"] = time
            active = None

    return {
        "algorithm": algorithm_name,
        **{
            key: round(
                average(
                    [
                        job[key]
                        for job in jobs
                        if job[key] is not None
                    ]
                ),
                2,
            )
            for key in ("waiting_time", "turnaround_time", "response_time")
        },
        "throughput": round(len(jobs) / time, 3) if time else 0.0,
    }


def average(values):
    return sum(values) / len(values) if values else 0.0


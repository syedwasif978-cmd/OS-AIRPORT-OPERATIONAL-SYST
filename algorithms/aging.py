def effective_priority(base_priority, wait_time, aging_interval=5.0):
    """Lower numeric priorities are better; aging never improves below -100."""
    if aging_interval <= 0:
        return base_priority
    steps = int(max(0.0, wait_time) // aging_interval)
    return max(-100, base_priority - steps)


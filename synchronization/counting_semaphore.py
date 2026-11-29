class CountingSemaphore:
    def __init__(self, capacity):
        if capacity < 1:
            raise ValueError("Semaphore capacity must be at least one.")
        self.capacity = capacity
        self.available = capacity
        self.active_ids = []

    def acquire(self, entity_id):
        if self.available == 0:
            return False
        if entity_id in self.active_ids:
            raise ValueError(f"{entity_id} already owns a semaphore permit.")
        self.available -= 1
        self.active_ids.append(entity_id)
        self.assert_invariant()
        return True

    def release(self, entity_id):
        if entity_id not in self.active_ids:
            raise ValueError(f"{entity_id} does not own a semaphore permit.")
        self.active_ids.remove(entity_id)
        self.available += 1
        self.assert_invariant()

    def assert_invariant(self):
        if not (0 <= self.available <= self.capacity):
            raise AssertionError("Semaphore permits are outside their valid range.")
        if len(self.active_ids) != self.capacity - self.available:
            raise AssertionError("Semaphore occupancy does not reconcile.")

    def snapshot(self):
        return {
            "capacity": self.capacity,
            "available": self.available,
            "occupants": list(self.active_ids),
        }


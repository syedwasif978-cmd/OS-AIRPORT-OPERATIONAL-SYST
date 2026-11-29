from synchronization.mutex import Mutex


class BoundedBuffer:
    def __init__(self, capacity):
        if capacity < 1:
            raise ValueError("Buffer capacity must be at least one.")
        self.capacity = capacity
        self.items = []
        self.empty_slots = capacity
        self.available_items = 0
        self.mutex = Mutex()
        self.operation_counter = 0

    def produce(self, item):
        if self.empty_slots == 0:
            return False
        operation_id = self._acquire_mutex("producer")
        if operation_id is None:
            return False
        self.empty_slots -= 1
        self.items.append(item)
        self.available_items += 1
        self.mutex.release(operation_id)
        self.assert_invariant()
        return True

    def consume(self):
        if self.available_items == 0:
            return None
        operation_id = self._acquire_mutex("consumer")
        if operation_id is None:
            return None
        item = self.items.pop(0)
        self.available_items -= 1
        self.empty_slots += 1
        self.mutex.release(operation_id)
        self.assert_invariant()
        return item

    def _acquire_mutex(self, role):
        self.operation_counter += 1
        operation_id = f"{role}-{self.operation_counter}"
        if not self.mutex.acquire(operation_id):
            return None
        return operation_id

    def assert_invariant(self):
        if not (0 <= len(self.items) <= self.capacity):
            raise AssertionError("Bounded buffer occupancy is invalid.")
        if self.empty_slots + len(self.items) != self.capacity:
            raise AssertionError("Empty-slot semaphore count does not reconcile.")
        if self.available_items != len(self.items):
            raise AssertionError("Available-item semaphore count does not reconcile.")

    def snapshot(self):
        return {
            "capacity": self.capacity,
            "occupancy": len(self.items),
            "items": list(self.items),
            "empty_slots": self.empty_slots,
            "available_items": self.available_items,
            "mutex_owner": self.mutex.owner,
        }

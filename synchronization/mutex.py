class Mutex:
    def __init__(self):
        self.owner = None

    def acquire(self, entity_id):
        if self.owner is not None:
            return False
        self.owner = entity_id
        return True

    def release(self, entity_id):
        if self.owner != entity_id:
            raise ValueError(f"{entity_id} does not own this mutex.")
        self.owner = None


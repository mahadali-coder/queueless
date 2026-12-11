class Inventory:
    def __init__(self):
        self.counts = {}

    def add(self, name, count=1):
        self.counts[name] = self.counts.get(name, 0) + count

    def remove(self, name, count=1):
        have = self.counts.get(name, 0)
        if count > have:
            raise ValueError("not enough " + name)
        self.counts[name] = have - count

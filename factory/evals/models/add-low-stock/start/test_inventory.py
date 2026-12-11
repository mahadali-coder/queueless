import unittest

from inventory import Inventory

from report import report


class InventoryTest(unittest.TestCase):
    def test_add_and_remove(self):
        stock = Inventory()
        stock.add("bolt", 5)
        stock.remove("bolt", 2)
        self.assertEqual(stock.counts["bolt"], 3)

    def test_cannot_remove_more_than_there_is(self):
        stock = Inventory()
        stock.add("nut")
        with self.assertRaises(ValueError):
            stock.remove("nut", 2)

    def test_report(self):
        stock = Inventory()
        stock.add("nut", 4)
        stock.add("bolt", 1)
        self.assertEqual(report(stock), "bolt: 1\nnut: 4")


if __name__ == "__main__":
    unittest.main()

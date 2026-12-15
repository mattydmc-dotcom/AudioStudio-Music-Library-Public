import random
import unittest
from .queue_order import ShuffleOrder

class ShuffleTests(unittest.TestCase):
    def test_complete_cycle(self):
        order = ShuffleOrder(100, 37, random.Random(42))
        values = [37] + [order.next() for _ in range(99)]
        self.assertEqual(set(values), set(range(100)))
        self.assertIsNone(order.next())

    def test_history(self):
        order = ShuffleOrder(10, 0, random.Random(42))
        first = order.next()
        second = order.next()
        self.assertEqual(order.previous(), first)
        self.assertEqual(order.next(), second)

    def test_repeat(self):
        order = ShuffleOrder(3, 0, random.Random(42))
        order.next()
        last = order.next()
        self.assertNotEqual(order.next(True), last)

    def test_single_track(self):
        order = ShuffleOrder(1, 0)
        self.assertIsNone(order.next())
        self.assertEqual(order.next(True), 0)

    def test_invalid_queue(self):
        with self.assertRaises(ValueError):
            ShuffleOrder(0, 0)

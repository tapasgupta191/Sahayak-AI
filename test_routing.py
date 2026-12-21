"""Offline checks. Supply fixed model outputs so routing bugs are reproducible."""
import unittest
from main import route
from state_manager import new_state
from entity_extractor import extract_time


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.state = new_state()

    def turn(self, text, intent, **fields):
        return route(self.state, text, lambda _: intent, lambda *_: fields)

    def test_interruption(self):
        self.turn("Book a service", "book_appointment")
        self.turn("Tapas", "other", name="Tapas")
        self.turn("Honda City", "provide_details", vehicle="Honda City")
        before = self.state.copy()
        reply, stop = self.turn("Kitna kharcha aayega?", "price_inquiry")
        self.assertFalse(stop)
        self.assertIn("Aaj", reply)
        self.assertEqual(before, self.state)
        self.turn("Tomorrow at 8 AM", "other")
        self.assertIsNone(self.state["time"])
        self.assertIsNotNone(self.state["date"])
        self.turn("11 AM", "other")
        self.assertEqual(self.state["time"], "11:00")
        self.turn("Change it to 3 PM", "reschedule_appointment")
        self.assertEqual(self.state["time"], "15:00")
        self.assertEqual(self.state["name"], "Tapas")
        self.assertEqual(self.state["vehicle"], "Honda City")

    def test_time(self):
        for text, result in [("Kal subah 10 baje", "10:00"), ("10:30 AM", "10:30"),
                             ("12 PM", "12:00"), ("12 AM", "00:00"), ("25:00", "invalid")]:
            self.assertEqual(extract_time(text), result)

    def test_no_false_actions(self):
        for label in ["price_inquiry", "other", "cancel_appointment",
                      "invalid_output", "reschedule_appointment"]:
            self.turn("tomorrow at 10 AM", label)
            self.assertEqual(self.state, new_state())
        self.assertTrue(self.turn("stop", "end_conversation")[1])

    def test_hours_and_grounding(self):
        self.turn("Tomorrow 6 PM", "book_appointment", name="Rahul")
        self.assertIsNone(self.state["name"])
        self.assertIsNone(self.state["time"])
        self.turn("9 AM", "other")
        self.assertEqual(self.state["time"], "09:00")


if __name__ == "__main__":
    unittest.main()

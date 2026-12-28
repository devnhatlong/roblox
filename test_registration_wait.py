import unittest
from unittest.mock import patch

import ocr_click as core


STEP = ("wait", "Stay in the game|For you|Unchecked", "60")


class RegistrationWaitTests(unittest.TestCase):
    def setUp(self):
        core.CONTROL.reset()

    def test_challenge_is_intermediate_and_then_waits_for_success(self):
        with patch.object(core, "wait_for_any", side_effect=["press and hold", "Unchecked"]) as find, \
             patch.object(core, "wait_human_check", return_value=True) as verify:
            self.assertTrue(core.run_steps([STEP], log=lambda _: None))
        self.assertEqual(find.call_count, 2)
        self.assertEqual(verify.call_args.kwargs["hold_tries"], 0)
        self.assertIn("Unchecked", find.call_args_list[1].args[0])

    def test_challenge_without_verification_is_failure(self):
        with patch.object(core, "wait_for_any", return_value="press and hold") as find, \
             patch.object(core, "wait_human_check", return_value=False):
            self.assertFalse(core.run_steps([STEP], log=lambda _: None))
        self.assertEqual(find.call_count, 1)

    def test_challenge_still_there_after_all_rounds_requests_restart(self):
        info = {}
        with patch.object(core, "wait_for_any", return_value="press and hold"), \
             patch.object(core, "wait_human_check", return_value=True) as verify:
            self.assertFalse(core.run_steps([STEP], log=lambda _: None, info=info))
        self.assertEqual(verify.call_count, core.HUMAN_ROUNDS)
        self.assertTrue(info.get("human_failed"))
        self.assertEqual(info.get("failed_step"), 0)

    def test_verification_timeout_requests_restart(self):
        info = {}
        with patch.object(core, "wait_for_any", return_value="press and hold"), \
             patch.object(core, "wait_human_check", return_value=False):
            self.assertFalse(core.run_steps([STEP], log=lambda _: None, info=info))
        self.assertTrue(info.get("human_failed"))

    def test_manual_challenge_positions_cursor_without_clicking(self):
        def find(_lines, term):
            return (120, 240) if term == "press and hold" else None

        with patch.object(core, "_now", side_effect=[0, 0.1, 22]), \
             patch.object(core, "_sleep"), \
             patch.object(core, "_beep"), \
             patch.object(core, "_focus_window") as focus, \
             patch.object(core, "move_mouse_to_client") as move, \
             patch.object(core, "_send_human_check_mouse") as click:
            result = core.wait_human_check(
                lambda _: None, {}, lambda _: 77, lambda _: object(),
                lambda _: [], find, timeout=1, hold_tries=0,
            )
        self.assertFalse(result)
        focus.assert_called_once_with(77)
        move.assert_called_once_with(77, 120, 240)
        click.assert_not_called()


if __name__ == "__main__":
    unittest.main()

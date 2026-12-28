import unittest
from unittest.mock import patch

import ocr_click as core


class BirthYearSelectionTests(unittest.TestCase):
    def test_reads_only_selected_row(self):
        lines = [
            ("2019", (460, 130, 44, 20)),
            ("2020", (460, 178, 44, 20)),
            ("2021", (460, 228, 44, 20)),
        ]
        self.assertEqual(core._year_at_selection(lines, 482, 188), 2020)

    def test_selects_2012_in_both_scroll_orders(self):
        for up_change in (-1, 1):
            with self.subTest(up_change=up_change):
                selected = [2020]
                wheel_inputs = []

                def lines(_image):
                    return [(str(selected[0] + offset), (460, 178 + offset * 50, 44, 20))
                            for offset in (-1, 0, 1)]

                def wheel(direction):
                    wheel_inputs.append(direction)
                    selected[0] += direction * up_change

                with patch.object(core, "YEAR_FIXED_SCROLL", True), \
                     patch.object(core, "wait_for_text", return_value=(1, object(), (482, 188))), \
                     patch.object(core, "read_lines", side_effect=lines), \
                     patch.object(core, "capture_window", return_value=object()), \
                     patch.object(core, "move_mouse_to"), \
                     patch.object(core, "_send_wheel", side_effect=wheel), \
                     patch.object(core, "wait_screen_stable"), \
                     patch.object(core, "_sleep"), \
                     patch.object(core.CONTROL, "check"):
                    self.assertTrue(core.ocr_select_birth_year("2020", "2012", log=lambda _: None))
                # 1 nấc thử + 1 nấc hoàn lại + đúng YEAR_SCROLL_NOTCHES nấc theo chiều đã xác định.
                # Cả hai kiểu lăn đều phải đi về phía 2012 (từ 2020 là 15 nấc xuống -> 2005).
                self.assertEqual(len(wheel_inputs), 2 + core.YEAR_SCROLL_NOTCHES)
                self.assertEqual(selected[0], 2020 - core.YEAR_SCROLL_NOTCHES)


if __name__ == "__main__":
    unittest.main()

import unittest

from common import rules


class RulesV1(unittest.TestCase):
    def test_case_a(self):
        self.assertEqual(rules.summary(["a.JPG", "b.Jpeg", "c.v1.PNG"]), [("jpeg", 1), ("jpg", 1), ("png", 1)])

    def test_case_b(self):
        self.assertEqual(rules.summary(["v.1.mp4"]), [("mp4", 1)])

    def test_case_c(self):
        with self.assertRaises(rules.RuleError):
            rules.summary(["README"])

    def test_empty_list(self):
        self.assertIsNone(rules.summary([]))

    def test_case_and_repeats(self):
        self.assertEqual(rules.summary(["x.MP4", "y.mp4", "z.MP4"]), [("mp4", 3)])

    def test_wrong_names(self):
        for name in (".jpg", "jpg.", "plain", ""):
            with self.assertRaises(rules.RuleError):
                rules.key_of(name)

    def test_describe(self):
        self.assertEqual(rules.describe([("mp4", 2), ("jpg", 1)]), "mp4: 2, jpg: 1")
        self.assertEqual(rules.describe(None), "нет")


if __name__ == "__main__":
    unittest.main()

"""Boundary cases for names used by the one-time PostgreSQL upgrade."""

import unittest

from rename_app import NEW_INDEX, OLD_INDEX, renamed_identifier


class IdentifierTests(unittest.TestCase):
    def test_explicit_django_index_fits_the_thirty_character_limit(self):
        self.assertEqual(renamed_identifier(OLD_INDEX), NEW_INDEX)
        self.assertLessEqual(len(NEW_INDEX), 30)

    def test_long_names_keep_distinct_endings_after_postgresql_limit(self):
        common = "warehouse_" + "x" * 45
        originals = [common + f"_{number:07d}" for number in range(100)]
        self.assertTrue(all(len(name) == 63 for name in originals))
        renamed = [renamed_identifier(name) for name in originals]
        self.assertEqual(len(set(renamed)), len(originals))
        self.assertTrue(all(len(name) <= 63 for name in renamed))
        self.assertEqual(renamed, [renamed_identifier(name) for name in originals])

    def test_foreign_key_names_replace_source_and_referenced_app(self):
        name = "warehouse_pallet_location_id_12345678_fk_warehouse_location_id"
        renamed = renamed_identifier(name)
        self.assertNotIn("warehouse", renamed)
        self.assertTrue(renamed.startswith("swiss_krono_vits_"))
        self.assertLessEqual(len(renamed), 63)

    def test_unexpected_non_ascii_legacy_names_fail_without_truncation(self):
        with self.assertRaises(ValueError):
            renamed_identifier("warehouse_палета")


if __name__ == "__main__":
    unittest.main()

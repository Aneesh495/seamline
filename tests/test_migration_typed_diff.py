import sys
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from migrate import field_changes, verify_intent


class TypedMigrationDiff(unittest.TestCase):
    def test_array_leaf_preserves_json_type_identity(self):
        before={"items":[{"count":1}]}
        after={"items":[{"count":True}]}
        self.assertEqual(field_changes(before,after),
                         [{"field":"items","before":[{"count":1}],"after":[{"count":True}]}])
        with self.assertRaisesRegex(RuntimeError,"unapproved field"):
            verify_intent(before,after,{},{})

    def test_structural_equality_ignores_map_order_not_types(self):
        self.assertEqual(field_changes({"items":[{"a":1,"b":2}]},
                                       {"items":[{"b":2,"a":1}]}),[])
        self.assertNotEqual(field_changes({"items":[1.0]},{"items":[1]}),[])

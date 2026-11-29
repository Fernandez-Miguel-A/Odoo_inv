from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from database_v1 import Database, quitar_acentos


class AccentRemovalTests(unittest.TestCase):
    def test_removes_accents_and_preserves_case(self) -> None:
        examples = (
            ("camión", "camion"),
            ("pingüino", "pinguino"),
            ("ÁRBOL", "ARBOL"),
        )

        for value, expected in examples:
            with self.subTest(value=value):
                self.assertEqual(quitar_acentos(value), expected)


class ProductSearchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.temporary_directory.name) / "products.sqlite3")
        supplier_id = self.database.save_supplier(
            {
                "name": "Search Supplier",
                "tax_id": "",
                "email": "",
                "phone": "",
                "address": "",
                "notes": "",
            }
        )
        self.product_id = self.database.save_product(
            {
                "name": "Searchable Widget",
                "reference": "REF-SEARCH-001",
                "barcode": "9876543210",
                "category": "Search Category",
                "product_type": "Search Type",
                "sale_price": 1234.5,
                "sales_tax": 17.5,
                "cost": 987.65,
                "purchase_tax": 8.25,
                "stock": 10,
                "min_stock": 1,
                "supplier_id": supplier_id,
                "sale_enabled": 1,
                "purchase_enabled": 1,
                "notes": "",
            }
        )

    def tearDown(self) -> None:
        self.database.connection.close()
        self.temporary_directory.cleanup()

    def test_search_matches_all_product_fields_and_numeric_values(self) -> None:
        search_terms = (
            "Searchable Widget",
            "REF-SEARCH-001",
            "Search Type",
            "Search Category",
            "1234.5",
            "17.5",
            "987.65",
            "8.25",
            "9876543210",
            "Search Supplier",
            "10",
            "1",
        )

        for term in search_terms:
            with self.subTest(term=term):
                products = self.database.list_products(term)
                self.assertIn(self.product_id, [product["id"] for product in products])


if __name__ == "__main__":
    unittest.main()

import json
import os
import sqlite3
import tempfile
import unittest

import main
import store


class FakeResponse:
    def raise_for_status(self):
        pass

    def json(self):
        return {'steps': [{'type': 'model_output', 'content': [{'type': 'text', 'text': 'Order more mice this week.'}]}]}


class FakeClient:
    def __init__(self):
        self.request = None

    def post(self, url, **kwargs):
        self.request = (url, kwargs)
        return FakeResponse()


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.original = store.PATH
        store.PATH = os.path.join(self.directory.name, 'shop.sqlite')
        with sqlite3.connect(store.PATH) as db:
            db.executescript('CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT);'
                             'CREATE TABLE products(id INTEGER PRIMARY KEY, sku TEXT, name TEXT, quantity INTEGER, minimum INTEGER, lead_days INTEGER, baseline REAL);'
                             'CREATE TABLE sales(id INTEGER PRIMARY KEY,product_id INTEGER,quantity INTEGER,sold_at TEXT);'
                             "INSERT INTO products VALUES(1,'MOUSE-01','Wireless Mouse',2,5,4,1.5);")

    def tearDown(self):
        store.PATH = self.original
        self.directory.cleanup()

    def test_forecast_uses_baseline_and_recommends_order(self):
        item = store.products()[0]
        self.assertEqual(item['daily_demand'], 1.5)
        self.assertEqual(item['status'], 'Restock')
        self.assertGreater(item['suggested_order'], 2)
        self.assertIn('supplier lead time', item['reason'])

    def test_chat_reads_actual_stock(self):
        self.assertIn('2 units', main.answer('How many mice?', '123', FakeClient()))
        self.assertIn('Wireless Mouse', main.answer('/restock', '123', FakeClient()))

    def test_llm_request_includes_grounded_inventory(self):
        previous = main.GEMINI_KEY
        main.GEMINI_KEY = 'test-only-key'
        try:
            fake = FakeClient()
            reply = main.answer('/ai How should I restock?', '123', fake)
            self.assertEqual(reply, 'Order more mice this week.')
            url, kwargs = fake.request
            self.assertIn('/interactions', url)
            self.assertEqual(kwargs['headers']['x-goog-api-key'], 'test-only-key')
            self.assertIn('Wireless Mouse', kwargs['json']['input'])
            self.assertEqual(kwargs['json']['model'], main.MODEL)
        finally:
            main.GEMINI_KEY = previous


if __name__ == '__main__':
    unittest.main()

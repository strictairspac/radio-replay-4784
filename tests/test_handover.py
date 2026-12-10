import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from app.errors import BusinessError, Conflict, Forbidden, Missing
from tests.support import CatalogCase, EDITOR, PUBLISHER, VIEWER


def amendment(key, sequence, receipt):
    return {"id": key, "sequence": sequence, "record": {
        "id": key, "series": "talks", "topics": ["harbor"], "regions": ["lowbank"],
        "starts": 0, "expires": 300, "minutes": 6, "value": 10,
        "status": "cleared", "receipt": receipt}}


class HandoverTests(CatalogCase):
    def amend(self, key, sequence=2, receipt="LIC-900"):
        return self.edit("ingest", {"events": [amendment(key, sequence, receipt)]},
                         f"{key}-{sequence}-{receipt}")

    def publish(self, generation, key="handover-publish"):
        return self.edit("publish", {"expected_generation": generation, "revision": 1}, key)

    def open_sheet(self, page_size=2):
        return self.catalog.open_handover(PUBLISHER, page_size)

    def test_pending_counts_survive_publish_mid_pagination(self):
        generation = self.seed()
        for offset, key in enumerate(("RF-TIDE", "RF-CANAL", "RF-NIGHT", "RF-TRAIN")):
            self.amend(key, 2, f"LIC-91{offset}")
        sheet = self.open_sheet(page_size=2)
        self.assertEqual((sheet["generation"], sheet["version"]), (generation, 1))
        self.assertEqual((sheet["total_items"], sheet["pending_items"]), (9, 4))
        first = self.catalog.handover_page(PUBLISHER, sheet["sheet"], 0)
        self.assertEqual(first["pending"], 0)
        # 头页读完时，四笔待发改证一起发布。
        published = self.publish(generation)
        self.assertEqual(published["generation"], generation + 1)
        # 整单不混版：后续翻页仍读单上注明的版次。
        one_pending = self.catalog.handover_page(PUBLISHER, sheet["sheet"], 2)
        self.assertEqual((one_pending["generation"], one_pending["pending"]), (generation, 1))
        two_pending = self.catalog.handover_page(PUBLISHER, sheet["sheet"], 3)
        self.assertEqual((two_pending["generation"], two_pending["pending"]), (generation, 2))
        status = self.catalog.handover_status(PUBLISHER, sheet["sheet"])
        self.assertEqual((status["generation"], status["pending_items"]), (generation, 4))

    def test_reversion_voids_old_pages_and_carries_full_verified_pages(self):
        generation = self.seed()
        self.amend("RF-TIDE", 2, "LIC-920")
        self.amend("RF-CANAL", 2, "LIC-921")
        sheet = self.open_sheet(page_size=2)
        self.assertTrue(self.catalog.verify_handover(PUBLISHER, sheet["sheet"], 1, 0)["recorded"])
        self.assertTrue(self.catalog.verify_handover(PUBLISHER, sheet["sheet"], 1, 3)["recorded"])
        retry = self.catalog.verify_handover(PUBLISHER, sheet["sheet"], 1, 3)
        self.assertFalse(retry["recorded"])
        self.assertEqual(retry["verified_items"], 3)
        self.amend("RF-NIGHT", 2, "LIC-922")
        self.publish(generation)
        swapped = self.catalog.reversion_handover(PUBLISHER, sheet["sheet"], 1)
        self.assertEqual((swapped["version"], swapped["generation"]), (2, generation + 1))
        self.assertEqual(swapped["pending_items"], 0)
        # 已核的整页保留；只装了一笔的旧尾页在新版变长，须重核。
        self.assertEqual((swapped["carried_pages"], swapped["verified_pages"]), (1, 1))
        with self.assertRaises(Conflict):
            self.catalog.verify_handover(PUBLISHER, sheet["sheet"], 1, 1)
        with self.assertRaises(Conflict):
            self.catalog.reversion_handover(PUBLISHER, sheet["sheet"], 1)

    def test_sign_requires_verified_pages_and_reports_latest_progress(self):
        generation = self.seed()
        self.amend("RF-TIDE", 2, "LIC-930")
        sheet = self.open_sheet(page_size=3)
        with self.assertRaises(Conflict) as ctx:
            self.catalog.sign_handover(EDITOR, sheet["sheet"], 1)
        self.assertEqual(ctx.exception.details["verified_pages"], 0)
        self.assertEqual(ctx.exception.details["total_pages"], 2)
        for index in (0, 1):
            self.catalog.verify_handover(PUBLISHER, sheet["sheet"], 1, index)
        signed = self.catalog.sign_handover(EDITOR, sheet["sheet"], 1)
        self.assertTrue(signed["recorded"])
        self.assertEqual((signed["status"], signed["signed_by"]), ("signed", EDITOR.name))
        self.assertEqual(signed["verified_items"], signed["total_items"])
        again = self.catalog.sign_handover(EDITOR, sheet["sheet"], 1)
        self.assertFalse(again["recorded"])
        with self.assertRaises(Conflict):
            self.catalog.reversion_handover(PUBLISHER, sheet["sheet"], 1)
        with self.assertRaises(Conflict):
            self.catalog.verify_handover(PUBLISHER, sheet["sheet"], 1, 0)

    def test_twenty_thousand_amendments_read_exactly_once_within_one_second(self):
        self.seed()
        for batch in range(10):
            events = [{"id": f"AMEND-{batch}-{index}", "sequence": 1,
                       "record": {"id": f"AMEND-{batch}-{index}",
                                  "receipt": f"LIC-{batch}{index:04}"}}
                      for index in range(2000)]
            self.edit("ingest", {"events": events}, f"bulk-{batch}")
        sheet = self.catalog.open_handover(PUBLISHER, 1000)
        self.assertEqual(sheet["pending_items"], 20000)
        started = time.monotonic()
        seen, pending, index = [], 0, 0
        while True:
            result = self.catalog.handover_page(PUBLISHER, sheet["sheet"], index)
            seen.extend(item["change"] for item in result["items"])
            pending += result["pending"]
            if not result["has_more"]:
                break
            index += 1
        elapsed = time.monotonic() - started
        self.assertEqual(len(seen), sheet["total_items"])
        self.assertEqual(len(set(seen)), len(seen))
        self.assertEqual(seen, sorted(seen))
        self.assertEqual(pending, sheet["pending_items"])
        self.assertLess(elapsed, 1.0)

    def test_concurrent_verify_same_page_counts_once(self):
        self.seed()
        sheet = self.open_sheet()
        gate = Barrier(2)

        def verify(_):
            gate.wait(timeout=5)
            return self.catalog.verify_handover(PUBLISHER, sheet["sheet"], 1, 0)["recorded"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(verify, range(2)))
        self.assertEqual(sorted(results), [False, True])
        status = self.catalog.handover_status(PUBLISHER, sheet["sheet"])
        self.assertEqual(status["verified_pages"], 1)

    def test_structural_guards(self):
        self.seed()
        sheet = self.open_sheet()
        with self.assertRaises(Missing):
            self.catalog.handover_page(PUBLISHER, "unknown-sheet", 0)
        with self.assertRaises(BusinessError):
            self.catalog.handover_page(PUBLISHER, sheet["sheet"], 99)
        with self.assertRaises(BusinessError):
            self.catalog.verify_handover(PUBLISHER, sheet["sheet"], 1, 99)
        with self.assertRaises(Conflict):
            self.catalog.reversion_handover(PUBLISHER, sheet["sheet"], 1)
        with self.assertRaises(BusinessError):
            self.catalog.open_handover(PUBLISHER, 0)

    def test_viewer_cannot_use_handover(self):
        self.seed()
        sheet = self.open_sheet()
        with self.assertRaises(Forbidden):
            self.catalog.open_handover(VIEWER)
        with self.assertRaises(Forbidden):
            self.catalog.handover_page(VIEWER, sheet["sheet"], 0)
        with self.assertRaises(Forbidden):
            self.catalog.verify_handover(VIEWER, sheet["sheet"], 1, 0)

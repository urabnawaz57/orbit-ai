import os
import tempfile
import unittest
from unittest.mock import patch

from backend.services import combined_analysis_service as commander
from backend.services import cross_matcher, rules_catalog
from backend.services import doc_type_detector as detector


class DocumentTypeDetectorAdversarialTests(unittest.TestCase):
    def test_invoice_title_beats_transport_references(self):
        text = (
            "COMMERCIAL INVOICE\nInvoice No: INV-REF-01\n"
            "Air Waybill No: 020-74829104\nVessel / Flight No: EK-502\n"
            "B/L Ref: OCEAN-REF-02\nUNIT PRICE: USD 10.00\nTOTAL AMOUNT: USD 20.00\n"
        )
        result = detector.classify(text)
        self.assertEqual(result["detected_type"], "INVOICE")
        self.assertIn("top-quarter title lock", result["decision_reason"])
        self.assertIsNone(detector.title_lock("EXPORT INVOICE No: REF-01\n"))

    def test_packing_title_beats_invoice_and_awb_references(self):
        text = (
            "PACKING LIST\nInvoice No: INV-99\nAWB No: 176-12345678\n"
            "Cartons: 20\nNet Weight: 19850.00 KGS\nGross Weight: 20100.00 KGS\n"
            "Dimensions: 1.2 CBM\n"
        )
        self.assertEqual(detector.classify(text)["detected_type"], "PACKING_LIST")

    def test_five_page_invoice_stays_invoice_despite_weight_summary(self):
        text = (
            "COMMERCIAL INVOICE\nInvoice Value: USD 15,000.00\n"
            "\f===== PAGE 2 =====\nCartons: 20\nNet Weight: 19850.00 KGS\n"
            "\f===== PAGE 3 =====\nCartons: 15\nGross Weight: 20000.00 KGS\n"
            "\f===== PAGE 4 =====\nDimensions: 3.2 CBM\n"
            "\f===== PAGE 5 =====\nTOTAL SHIPMENT SUMMARY: 35 cartons, 19850.00 KGS\n"
        )
        self.assertEqual(detector.classify(text)["detected_type"], "INVOICE")

    def test_spaced_ocr_commercial_invoice_title_is_normalized(self):
        text = (
            "C O M M E R C I A L   I N V O I C E\n"
            "Unit Price: USD 4.00\nTotal Amount: USD 8.00\n"
        )
        self.assertEqual(detector.classify(text)["detected_type"], "INVOICE")

    def test_spaced_ocr_packing_title_is_normalized(self):
        text = "P A C K I N G   L I S T\nNet Weight: 4.00 KGS\nGross Weight: 5.00 KGS\n"
        self.assertEqual(detector.classify(text)["detected_type"], "PACKING_LIST")

    def test_air_waybill_title_and_mawb_number_classify_as_air(self):
        text = (
            "EMIRATES SKYCARGO — AIR WAYBILL | MAWB: 176-84920145\n"
            "Airport of Departure: DXB\nAirport of Destination: LHR\n"
            "Chargeable Weight: 125.00 KGS\n"
        )
        self.assertEqual(detector.classify(text)["detected_type"], "AIR_WAYBILL")

    def test_air_waybill_no_banner_uses_structural_signatures(self):
        text = (
            "Airline document reference: 176-84920145\nAirport of Departure: DXB\n"
            "Airport of Destination: LHR\nFlight / Date: EK-001 / 22 NOV 2026\n"
            "Chargeable Weight: 125.00 KGS\nHandling Information: KEEP DRY\n"
        )
        self.assertIsNone(detector.title_lock(text))
        self.assertEqual(detector.classify(text)["detected_type"], "AIR_WAYBILL")

    def test_ocean_bill_title_beats_vessel_flight_reference(self):
        text = (
            "OCEAN BILL OF LADING\nVessel / Flight No: MSC-001\n"
            "Port of Loading: Shanghai\nPort of Discharge: Rotterdam\n"
            "Shipped on Board: 20 NOV 2026\n"
        )
        self.assertEqual(detector.classify(text)["detected_type"], "BILL_OF_LADING")

    def test_invoice_vessel_flight_label_does_not_score_as_awb(self):
        text = (
            "Unit Price: USD 10.00\nTotal Amount: USD 100.00\n"
            "Incoterms: CIF London\nVessel / Flight No: EK-502\n"
            "Air Waybill No: 020-74829104\n"
        )
        result = detector.classify(text)
        self.assertNotEqual(result["detected_type"], "AIR_WAYBILL")

    def test_swift_mt700_without_banner_uses_tag_signatures(self):
        text = (
            ":40A: IRREVOCABLE\n:20: CREDIT-REF\n:31C: 261101\n"
            ":31D: 270101 LONDON\n:32B: USD 10000,00\n"
        )
        self.assertEqual(detector.classify(text)["detected_type"], "LETTER_OF_CREDIT")

    def test_goods_declaration_title_maps_to_customs_type(self):
        self.assertEqual(
            detector.classify("GOODS DECLARATION\nDeclarant: Exporter\n")["detected_type"],
            "CUSTOMS_DECLARATION")

    def test_certificate_of_origin_title_maps_to_origin_type(self):
        self.assertEqual(
            detector.classify(
                "PREFERENTIAL CERTIFICATE OF ORIGIN\nCountry of Origin: India\n"
            )["detected_type"],
            "CERTIFICATE_OF_ORIGIN")

    def test_page_two_title_cannot_override_page_one(self):
        text = (
            "Shipment reference: REF-01\nGoods description: machinery\n"
            "\f===== PAGE 2 =====\nAIR WAYBILL\n"
            "Airport of Departure: DXB\n"
        )
        self.assertIsNone(detector.title_lock(text))
        self.assertEqual(detector.classify(text)["detected_type"], "UNKNOWN")

    def test_wrong_bill_slot_detection_is_confidently_reroutable(self):
        text = (
            "AIR WAYBILL\nMAWB: 176-84920145\n"
            "Airport of Departure: DXB\nAirport of Destination: LHR\n"
        )
        result = detector.detect(text, "BILL_OF_LADING")
        self.assertEqual(result["detected_type"], "AIR_WAYBILL")
        self.assertTrue(result["auto_reroute"])
        self.assertGreaterEqual(result["detection_confidence"], 0.85)

    def test_exclusive_transport_slots_keep_rules_input_isolated(self):
        sea = {"bill_of_lading": {
            "document_type": "BILL_OF_LADING",
            "fields": {"vessel_name": {"value": "Vessel"}, "container_number": {"value": "ABCD1234567"}},
        }}
        air = {"air_waybill": {
            "document_type": "AIR_WAYBILL",
            "fields": {"airport_of_departure": {"value": "DXB"}},
        }}
        self.assertEqual(commander._detect_transport(sea), "SEA")
        self.assertEqual(commander._detect_transport(air), "AIR")
        self.assertEqual(set(commander._rules_input(sea)), {"bill_of_lading"})
        air_rules = commander._rules_input(air)
        self.assertEqual(set(air_rules), {"air_waybill"})
        self.assertEqual(air_rules["air_waybill"]["document_type"], "AIR_WAYBILL")

        sea_text = (
            "COMMERCIAL INVOICE\nVessel / Flight No: EK-502\n"
            "OCEAN BILL OF LADING\nPort of Loading: Shanghai\n"
        )
        sea_rules = commander._rules_input(sea)
        air_only = lambda checks: [
            check for check in checks
            if (check.get("code") == "PRESENCE_AIR_WAYBILL"
                or str(check.get("code", "")).startswith("RULE_MC99"))
            and check.get("status") not in ("SKIP", "SKIPPED", "NOT_APPLICABLE")
        ]
        sea_cross = cross_matcher.run_cross_match(sea_rules, sea_text, "US")
        sea_catalog = rules_catalog.run_catalog_checks(sea_rules, sea_text, False, None)
        self.assertEqual(air_only(sea_cross.get("checks", [])), [])
        self.assertEqual(air_only(sea_catalog.get("checks", [])), [])

    def test_awb_uploaded_in_bill_slot_is_rerouted_and_sea_rules_stay_inactive(self):
        text = (
            "EMIRATES SKYCARGO — AIR WAYBILL | MAWB: 176-84920145\n"
            "Airport of Departure: DXB\nAirport of Destination: LHR\n"
            "Chargeable Weight: 125.00 KGS\n"
        )
        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", encoding="utf-8",
                                         delete=False) as file:
            file.write(text)
            path = file.name

        def fake_parse(_path, expected_doc_type=""):
            return {
                "text": text,
                "mime_type": "text/plain",
                "confidence": 0.99,
                "extraction_confidence": 0.99,
                "detection": detector.detect(text, expected_doc_type),
            }

        def fake_extract(**kwargs):
            return {
                "document_type": kwargs["expected_doc_type"],
                "confidence_avg": 0.99,
                "fields": {
                    "airport_of_departure": {"value": "DXB"},
                    "airport_of_destination": {"value": "LHR"},
                    "chargeable_weight": {"value": "125.00 KGS"},
                },
                "_slot_mismatch": {"value": False},
            }

        try:
            with patch.object(
                    commander.parser, "extract_text_any", side_effect=fake_parse), \
                    patch.object(
                        commander.xpipe, "extract_document", side_effect=fake_extract):
                result = commander.analyze_documents(
                    bill_of_lading_path=path, purge_temp=False)
            self.assertEqual(set(result["extracted"]), {"air_waybill"})
            self.assertEqual(result["profile"]["transport_mode"], "AIR")
            self.assertEqual(result["profile"]["rerouted_slots"], ["air_waybill"])
            sea_only_codes = {
                "PRESENCE_BILL_OF_LADING", "X12_CONTAINER", "X13_SEAL",
                "UCP_05_BL_SIGNED", "UCP_06_SHIPPED_ON_BOARD",
            }
            active_sea_checks = [
                check for check in result["cross_match"]["checks"]
                if check.get("code") in sea_only_codes
                and check.get("status") not in ("SKIP", "SKIPPED")
            ]
            self.assertEqual(active_sea_checks, [])
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
            commander.release_queue(path)


if __name__ == "__main__":
    unittest.main()

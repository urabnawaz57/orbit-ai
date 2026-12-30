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

    def test_insurance_certificate_title_maps_to_insurance_slot(self):
        text = (
            "MARINE INSURANCE CERTIFICATE\nPolicy No: MC-2026-001\n"
            "Insurer: Global Underwriter\nSum Insured: USD 10,000.00\n"
        )
        self.assertEqual(detector.classify(text)["detected_type"], "INSURANCE_CERTIFICATE")
        self.assertEqual(commander.SLOT_EXPECTED["insurance_certificate"],
                         "INSURANCE_CERTIFICATE")

    def test_insurance_extraction_keeps_coverage_and_policy_fields_separate(self):
        from backend.services.field_extractors import extract_raw_fields

        fields = extract_raw_fields(
            "MARINE INSURANCE CERTIFICATE\nPolicy No: MC-2026-001\n"
            "Insurer: Global Underwriter\nSum Insured: USD 10,000.00\n")
        self.assertEqual(fields["insurance_policy_number"], "MC-2026-001")
        self.assertEqual(fields["coverage_amount"], "10,000.00")
        self.assertEqual(fields["insurer_name"], "Global Underwriter")

    def test_cross_field_stress_keeps_weight_hs_incoterms_and_packages_isolated(self):
        from backend.services.field_extractors import extract_raw_fields

        weight_fields = extract_raw_fields(
            "NET WEIGHT: 19850.00 KGS\nContainer No: ABCD1234567\n")
        self.assertEqual(weight_fields["net_weight"], "19850.00")
        self.assertNotIn("hs_code", weight_fields)

        invoice_fields = extract_raw_fields(
            "Incoterms: CIF GOTHENBURG / LC\nBuyer: Nordic Retail Group AB\n")
        self.assertEqual(invoice_fields["incoterms"], "CIF GOTHENBURG")
        self.assertNotIn("Nordic Retail Group AB", invoice_fields["incoterms"])

        package_fields = extract_raw_fields("00\nTOTAL\nCARTONS\n500 CARTONS\n")
        self.assertEqual(package_fields["number_of_packages"], "500")

        transport_fields = extract_raw_fields(
            "Seal No: CMAU88102\nContainer No: ABCD1234567\n"
            "Marks & Nos: CARTON 1-10\n")
        self.assertEqual(transport_fields["seal_number"], "CMAU88102")
        self.assertEqual(transport_fields["container_number"], "ABCD1234567")
        self.assertEqual(transport_fields["marks_and_numbers"], "CARTON 1-10")

        party_fields = extract_raw_fields(
            "Seller: GLOBAL TRADE EXPORTS LTD.\nExporter Ref: EXP-00281\n"
            "Authorized Signatory: QRS2026\nBuyer: INTERNATIONAL RETAIL LLC\n")
        self.assertEqual(party_fields["seller_name"], "GLOBAL TRADE EXPORTS LTD")
        self.assertEqual(party_fields["buyer_name"], "INTERNATIONAL RETAIL LLC")
        self.assertNotIn("EXP-00281", party_fields["seller_name"])

    def test_customs_and_insurance_critical_discrepancy_checks_are_additive(self):
        data = {
            "invoice": {
                "hs_code": {"value": "1234.56"},
                "country_of_origin": {"value": "India"},
                "gross_weight": {"value": "500.00"},
                "number_of_packages": {"value": "10"},
                "total_amount": {"value": "1000.00"},
                "currency": {"value": "USD"},
                "incoterms": {"value": "CIF London"},
            },
            "customs_declaration": {
                "hs_code": {"value": "1234.57"},
                "country_of_origin": {"value": "Vietnam"},
                "gross_weight": {"value": "600.00"},
                "number_of_packages": {"value": "12"},
                "customs_value": {"value": "1200.00"},
                "currency": {"value": "USD"},
            },
            "insurance_certificate": {
                "coverage_amount": {"value": "1000.00"},
                "currency": {"value": "USD"},
            },
        }
        checks, errors = commander._supplemental_trade_checks(commander._rules_input({
            slot: {"document_type": slot.upper(), "fields": fields}
            for slot, fields in data.items()
        }))
        critical = {check["code"] for check in checks
                    if check["status"] == "CRITICAL_FAIL"}
        self.assertTrue({
            "RKC_HS_CODE", "RKC_COUNTRY_OF_ORIGIN", "RKC_GROSS_WEIGHT",
            "RKC_PACKAGE_COUNT", "RKC_CUSTOMS_VALUE", "INSURANCE_110_CIF_CIP",
        }.issubset(critical))
        self.assertEqual(len(errors), len(checks))

    def test_insurance_at_110_percent_does_not_fail(self):
        data = {
            "invoice": {
                "total_amount": {"value": "1000.00"},
                "currency": {"value": "USD"},
                "incoterms": {"value": "CIP Paris"},
            },
            "insurance_certificate": {
                "coverage_amount": {"value": "1100.00"},
                "currency": {"value": "USD"},
            },
        }
        checks, errors = commander._supplemental_trade_checks(
            commander._rules_input({
                slot: {"fields": fields} for slot, fields in data.items()
            }))
        self.assertEqual(checks, [])
        self.assertEqual(errors, [])

    def test_six_document_customs_batch_routes_and_checks_digital_and_simulated_ocr(self):
        documents = [
            ("COMMERCIAL INVOICE\n", "INVOICE", {
                "hs_code": "1234.56", "country_of_origin": "India",
                "gross_weight": "500.00", "number_of_packages": "10",
                "total_amount": "1000.00", "currency": "USD",
                "incoterms": "CIF London",
            }),
            ("PACKING LIST\n", "PACKING_LIST", {
                "gross_weight": "500.00", "number_of_packages": "10",
            }),
            ("OCEAN BILL OF LADING\n", "BILL_OF_LADING", {
                "container_number": "ABCD1234567", "seal_number": "SEAL-001",
            }),
            ("GOODS DECLARATION\n", "CUSTOMS_DECLARATION", {
                "hs_code": "1234.57", "country_of_origin": "Vietnam",
                "gross_weight": "600.00", "number_of_packages": "12",
                "customs_value": "1200.00", "currency": "USD",
            }),
            ("CERTIFICATE OF ORIGIN\n", "CERTIFICATE_OF_ORIGIN", {
                "country_of_origin": "Vietnam",
            }),
            ("MARINE INSURANCE CERTIFICATE\n", "INSURANCE_CERTIFICATE", {
                "insurance_policy_number": "POL-1", "insurer_name": "Global Underwriter",
                "coverage_amount": "1000.00", "currency": "USD",
            }),
        ]

        for simulated_ocr in (False, True):
            paths = []
            uploads = []
            by_text = {}
            for index, (title, doc_type, values) in enumerate(documents):
                text = title + f"Document reference: DOC-{index + 1}\n"
                with tempfile.NamedTemporaryFile(
                        mode="w", suffix=".txt", encoding="utf-8", delete=False) as file:
                    file.write(text)
                    paths.append(file.name)
                by_text[text] = (doc_type, values)
                uploads.append({
                    "document_id": f"auto-{index}",
                    "path": file.name,
                    "tag": "auto",
                    "filename": f"document-{index}.txt",
                })

            def fake_parse(path, expected_doc_type=""):
                with open(path, encoding="utf-8") as file:
                    text = file.read()
                return {
                    "text": text,
                    "mime_type": "text/plain",
                    "is_scanned": simulated_ocr,
                    "confidence": 0.99,
                    "extraction_confidence": 0.99,
                    "detection": detector.detect(text, expected_doc_type),
                }

            def fake_extract(**kwargs):
                doc_type, values = by_text[kwargs["local_text"]]
                return {
                    "document_type": doc_type,
                    "confidence_avg": 0.99,
                    "fields": {key: {"value": value, "confidence": 0.99}
                               for key, value in values.items()},
                    "_slot_mismatch": {"value": False},
                }

            try:
                with patch.object(
                        commander.parser, "extract_text_any", side_effect=fake_parse), \
                        patch.object(
                            commander.xpipe, "extract_document", side_effect=fake_extract):
                    result = commander.analyze_documents(
                        additional_documents=uploads, purge_temp=False)
                self.assertEqual(result["documents_count"], 6)
                self.assertEqual(set(result["extracted"]), {
                    "invoice", "packing_list", "bill_of_lading", "customs_declaration",
                    "certificate_of_origin", "insurance_certificate",
                })
                self.assertTrue(all(
                    doc["document_type"] != "UNKNOWN"
                    for doc in result["extracted"].values()))
                codes = {check.get("code") for check in result["cross_match"]["checks"]}
                self.assertTrue({
                    "RKC_HS_CODE", "RKC_COUNTRY_OF_ORIGIN", "RKC_GROSS_WEIGHT",
                    "RKC_PACKAGE_COUNT", "RKC_CUSTOMS_VALUE", "RKC_CERTIFICATE_ORIGIN",
                    "INSURANCE_110_CIF_CIP",
                }.issubset(codes))
                self.assertEqual(result["profile"]["transport_mode"], "SEA")
            finally:
                for path in paths:
                    try:
                        os.remove(path)
                    except OSError:
                        pass
                    commander.release_queue(path)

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

import re

import pytest

from backend.services import (
    combined_analysis_service as commander,
    cross_matcher,
    doc_type_detector,
    extraction_pipeline,
    rules_catalog,
    rules_registry,
)
from backend.api import ai_docs


_STATUS = {"PASS", "WARNING", "CRITICAL_FAIL", "FAIL", "SKIP", "NOT_APPLICABLE"}


def _field_map(**values):
    return {key: {"value": value, "confidence": 0.99} for key, value in values.items()}


def _document(doc_type, text, fields):
    return {
        "document_type": doc_type,
        "fields": _field_map(**fields),
        "_text": text,
    }


def _invoice(incoterm="CIF London", pages=False):
    first_page_total = "9,000.00" if pages else "10,000.00"
    head = (
        "COMMERCIAL INVOICE\nInvoice No: INV-001\nInvoice Date: 01 NOV 2026\n"
        "Seller: Exporter Example Ltd.\nBuyer: Importer Example LLC\n"
        f"Incoterms: {incoterm}\nCurrency: USD\nCountry of Origin: India\n"
        "Port of Loading: Mumbai\nPort of Discharge: Hamburg\n"
        "HS Code: 1234.56\nUnit Price: USD 100.00\n"
        f"Total Amount: USD {first_page_total}\n"
    )
    tail = (
        "TOTAL SHIPMENT SUMMARY\nTotal Packages: 100 CARTONS\n"
        "Total Net Weight: 480.00 KGS\nTotal Gross Weight: 500.00 KGS\n"
        "Total Amount: USD 10,000.00\n"
    )
    text = head
    if pages:
        text = head + "\fPAGE 2\nLine items continued.\fPAGE 3\nLine items continued." \
            "\fPAGE 4\nLine items continued.\fPAGE 5\n" + tail
    fields = {
        "invoice_number": "INV-001", "invoice_date": "01 NOV 2026",
        "seller_name": "Exporter Example Ltd.", "buyer_name": "Importer Example LLC",
        "incoterms": incoterm, "currency": "USD", "country_of_origin": "India",
        "port_of_loading": "Mumbai", "port_of_discharge": "Hamburg",
        "hs_code": "1234.56", "unit_price": "100.00", "total_amount": "10000.00",
        "number_of_packages": "100", "gross_weight": "500.00", "net_weight": "480.00",
        "cbm": "12.50", "goods_description": "Industrial textile products",
        "insurance_amount": "10000.00", "line_items": [
            {"quantity": 100, "unit_price": 100, "line_amount": 10000},
        ],
    }
    return text, fields


def _packing_list(pages=False):
    first_page_packages = "90" if pages else "100"
    first_page_net = "470.00" if pages else "480.00"
    first_page_gross = "490.00" if pages else "500.00"
    head = (
        "PACKING LIST\nInvoice No: INV-001\nMarks & Nos: CARTON 1-100\n"
        f"Net Weight: {first_page_net} KGS\nGross Weight: {first_page_gross} KGS\n"
        f"Packages: {first_page_packages} CARTONS\nMeasurement: 11.50 CBM\n"
        "Description of Goods: Industrial textile products\n"
    )
    tail = (
        "TOTAL SHIPMENT SUMMARY\nTotal Packages: 100 CARTONS\n"
        "Total Net Weight: 480.00 KGS\nTotal Gross Weight: 500.00 KGS\n"
        "Total Measurement: 12.50 CBM\n"
    )
    text = head
    if pages:
        text = head + "\fPAGE 2\nPacking rows continued.\fPAGE 3\nPacking rows continued." \
            "\fPAGE 4\nPacking rows continued.\fPAGE 5\n" + tail
    fields = {
        "invoice_number": "INV-001", "marks_and_numbers": "CARTON 1-100",
        "net_weight": "480.00", "gross_weight": "500.00",
        "number_of_packages": "100", "cbm": "12.50",
        "goods_description": "Industrial textile products", "hs_code": "1234.56",
        "country_of_origin": "India",
    }
    return text, fields


def _bill_of_lading(late=False, freight="PREPAID"):
    on_board = "22 NOV 2026" if late else "10 NOV 2026"
    text = (
        "OCEAN BILL OF LADING\nB/L No: BL-001\nShipper: Exporter Example Ltd.\n"
        "Consignee: Importer Example LLC\nNotify Party: Importer Example LLC\n"
        "Vessel: MV Example\nVoyage: 42A\nPort of Loading: Mumbai\n"
        "Port of Discharge: Hamburg\nContainer No: CSQU3054383\nSeal No: SEAL-001\n"
        f"Gross Weight: 500.00 KGS\nNet Weight: 480.00 KGS\n"
        f"Shipped on Board: {on_board}\nSigned by carrier as agent.\n"
        "Freight " + freight + "\nGoods: Industrial textile products\n"
    )
    fields = {
        "bl_number": "BL-001", "invoice_number": "INV-001",
        "shipper": "Exporter Example Ltd.", "seller_name": "Exporter Example Ltd.",
        "consignee": "Importer Example LLC", "notify_party": "Importer Example LLC",
        "vessel_name": "MV Example", "voyage_number": "42A",
        "port_of_loading": "Mumbai", "port_of_discharge": "Hamburg",
        "container_number": "CSQU3054383", "seal_number": "SEAL-001",
        "gross_weight": "500.00", "net_weight": "480.00", "cbm": "12.50",
        "bl_date": on_board, "clean_on_board_date": on_board,
        "clean_on_board": "SHIPPED ON BOARD", "signed_by": "Carrier as agent",
        "freight_terms": freight, "number_of_originals": "3",
        "goods_description": "Industrial textile products", "hs_code": "1234.56",
        "country_of_origin": "India", "number_of_packages": "100",
    }
    return text, fields


def _air_waybill():
    text = (
        "AIR WAYBILL\nMAWB: 020-12345678\nShipper: Exporter Example Ltd.\n"
        "Consignee: Importer Example LLC\nAirport of Departure: BOM\n"
        "Airport of Destination: FRA\nFlight / Date: AB-42 / 10 NOV 2026\n"
        "Chargeable Weight: 500.00 KGS\nGross Weight: 500.00 KGS\n"
        "Number of Pieces: 100\nFreight Collect\n"
        "Nature and Quantity of Goods: Industrial textile products\n"
    )
    fields = {
        "awb_number": "020-12345678", "mawb_number": "020-12345678",
        "shipper_name": "Exporter Example Ltd.", "seller_name": "Exporter Example Ltd.",
        "consignee": "Importer Example LLC", "airport_of_departure": "BOM",
        "airport_of_destination": "FRA", "flight_number": "AB-42",
        "executed_date": "10 NOV 2026", "flight_date": "10 NOV 2026",
        "gross_weight": "500.00", "chargeable_weight": "500.00",
        "number_of_packages": "100", "freight_terms": "COLLECT",
        "goods_description": "Industrial textile products", "hs_code": "1234.56",
        "country_of_origin": "India",
    }
    return text, fields


def _letter_of_credit():
    text = (
        "SWIFT MT700\n:40A: IRREVOCABLE\n:20: LC-001\n:31C: 26 NOV 2026\n"
        ":31D: 30 DEC 2026 LONDON\n:32B: USD 10000,00\n"
        ":44C: 20 NOV 2026\n:44E: MUMBAI\n:44F: HAMBURG\n"
        ":45A: Industrial textile products\n:46A: Signed commercial invoice and transport document\n"
        ":48: Documents within 21 days\nApplicant: Importer Example LLC\n"
        "Beneficiary: Exporter Example Ltd.\n"
    )
    fields = {
        "lc_number": "LC-001", "lc_date": "26 NOV 2026",
        "expiry_date": "30 DEC 2026", "latest_shipment_date": "20 NOV 2026",
        "lc_amount": "10000.00", "currency": "USD",
        "applicant": "Importer Example LLC", "beneficiary": "Exporter Example Ltd.",
        "goods_description": "Industrial textile products", "partial_shipment": "ALLOWED",
        "transshipment": "ALLOWED", "port_of_loading": "Mumbai",
        "port_of_discharge": "Hamburg", "presentation_period": "21",
        "issuing_bank": "Example Bank",
    }
    return text, fields


def _customs_declaration():
    text = (
        "GOODS DECLARATION\nHS Code: 1234.57\nCountry of Origin: Vietnam\n"
        "Customs Value: USD 9,500.00\nGross Weight: 550.00 KGS\n"
        "Net Weight: 530.00 KGS\nNumber of Packages: 101 CARTONS\n"
        "Declarant: Customs Agent\n"
    )
    fields = {
        "hs_code": "1234.57", "country_of_origin": "Vietnam",
        "customs_value": "9500.00", "currency": "USD",
        "gross_weight": "550.00", "net_weight": "530.00",
        "number_of_packages": "101", "goods_description": "Industrial textile products",
    }
    return text, fields


def _origin_certificate():
    text = (
        "CERTIFICATE OF ORIGIN\nCountry of Origin: Vietnam\n"
        "Certify that the goods are of Vietnamese origin.\n"
        "Origin Criteria: Wholly obtained.\n"
    )
    fields = {
        "country_of_origin": "Vietnam", "goods_description": "Industrial textile products",
        "hs_code": "1234.56", "invoice_number": "INV-001",
    }
    return text, fields


def _insurance_certificate():
    text = (
        "MARINE CARGO INSURANCE POLICY\nPolicy No: POL-001\n"
        "Insurer: Global Underwriter\nSum Insured: USD 10,000.00\n"
        "Institute Cargo Clauses: A\n"
    )
    fields = {
        "insurance_policy_number": "POL-001", "insurer_name": "Global Underwriter",
        "coverage_amount": "10000.00", "currency": "USD",
        "risks_covered": "Institute Cargo Clauses A",
        "goods_description": "Industrial textile products",
        "invoice_number": "INV-001", "country_of_origin": "India",
    }
    return text, fields


def _scenario(kind):
    invoice, inv_fields = _invoice(
        incoterm="CIP Paris" if kind == "air" else "CIF London",
        pages=kind == "lc")
    packing, pl_fields = _packing_list(pages=kind == "lc")
    if kind == "sea":
        bl, bl_fields = _bill_of_lading()
        return {
            "invoice": ("INVOICE", invoice, inv_fields),
            "packing_list": ("PACKING_LIST", packing, pl_fields),
            "bill_of_lading": ("BILL_OF_LADING", bl, bl_fields),
        }, False
    if kind == "air":
        awb, awb_fields = _air_waybill()
        return {
            "invoice": ("INVOICE", invoice, inv_fields),
            "packing_list": ("PACKING_LIST", packing, pl_fields),
            "auto_awb": ("AIR_WAYBILL", awb, awb_fields),
        }, False
    if kind == "lc":
        bl, bl_fields = _bill_of_lading(late=True)
        lc, lc_fields = _letter_of_credit()
        inv_fields["invoice_date"] = "10 NOV 2026"
        inv_fields["lc_number"] = "LC-001"
        bl_fields["lc_number"] = "LC-001"
        return {
            "invoice": ("INVOICE", invoice, inv_fields),
            "packing_list": ("PACKING_LIST", packing, pl_fields),
            "bill_of_lading": ("BILL_OF_LADING", bl, bl_fields),
            "letter_of_credit": ("LETTER_OF_CREDIT", lc, lc_fields),
        }, True
    customs, customs_fields = _customs_declaration()
    origin, origin_fields = _origin_certificate()
    documents = {
        "invoice": ("INVOICE", invoice, inv_fields),
        "packing_list": ("PACKING_LIST", packing, pl_fields),
        "bill_of_lading": ("BILL_OF_LADING", _bill_of_lading()[0], _bill_of_lading()[1]),
        "customs_declaration": ("CUSTOMS_DECLARATION", customs, customs_fields),
        "certificate_of_origin": ("CERTIFICATE_OF_ORIGIN", origin, origin_fields),
    }
    if kind == "customs_insurance":
        insurance, insurance_fields = _insurance_certificate()
        documents["insurance_certificate"] = (
            "INSURANCE_CERTIFICATE", insurance, insurance_fields)
    return documents, False


def _ocr_simulation(text):
    return "\n".join(("  " + re.sub(r" {2,}", " ", line.strip()) + "  ")
                     if line.strip() and not line.strip().startswith(":")
                     else line for line in text.splitlines())


def _engine_input(documents, scanned):
    extracted = {}
    text_sections = []
    for slot, (doc_type, text, values) in documents.items():
        routed_slot = "air_waybill" if slot == "auto_awb" else slot
        final_text = _ocr_simulation(text) if scanned else text
        detected = doc_type_detector.classify(final_text)
        assert detected["detected_type"] == doc_type, (slot, detected)
        extracted[routed_slot] = {
            "document_type": doc_type,
            "fields": _field_map(**values),
        }
        text_sections.append(f"===== {routed_slot.upper()} =====\n{final_text}")
    text = "\n".join(text_sections)
    rule_data = commander._rules_input(extracted)
    for slot, section in zip(extracted, text_sections):
        rule_data[slot]["_text"] = section
    return extracted, rule_data, text


def _checks_for(documents, scanned, lc_on):
    _, data, text = _engine_input(documents, scanned)
    cross = cross_matcher.run_cross_match(data, text, "US")
    catalog = rules_catalog.run_catalog_checks(data, text, lc_on, None)
    extra, extra_errors = commander._supplemental_trade_checks(data)
    checks = list(cross.get("checks", [])) + list(catalog.get("checks", [])) + extra
    assert all(check.get("status") in _STATUS for check in checks)
    return checks, extra_errors


def _codes(checks, code):
    return [check for check in checks if check.get("code") == code]


def test_engine_inventory_contains_all_103_registered_rules():
    master = {rule["rule_id"] for rule in rules_catalog._master().get("rules", [])}
    registry = {rule[0] for rule in rules_registry.RULES}
    assert len(master) == 68
    assert len(registry) == 35
    assert len(master | registry) == 103
    assert set(rules_catalog.EXECUTABLE_MASTER) == master
    assert set(cross_matcher.RULE_FNS) | {"DOCUMENTS_PRESENT"} == registry


def test_legacy_ai_docs_routes_import_without_missing_document_service():
    assert ai_docs.MAX_FILES == 6
    assert not ai_docs._LEGACY_ANALYZER_AVAILABLE
    assert "INSURANCE_CERTIFICATE" in ai_docs.ALLOWED_DOC_TYPES


@pytest.mark.parametrize("scanned", [False, True], ids=["digital-text", "simulated-ocr"])
@pytest.mark.parametrize(
    "kind",
    ["sea", "air", "lc", "customs", "customs_insurance"],
    ids=[
        "sea-no-lc",
        "air-freight-auto-detect",
        "multi-page-sea-lc",
        "customs-clearance",
        "customs-and-marine-insurance",
    ],
)
def test_complete_shipment_rule_engines_across_document_types(kind, scanned):
    documents, lc_on = _scenario(kind)
    checks, errors = _checks_for(documents, scanned, lc_on)
    assert all(check.get("code") and check.get("status") in _STATUS for check in checks)
    codes = {check.get("code") for check in checks}

    if kind == "sea":
        assert {"PRESENCE_BILL_OF_LADING", "X12_CONTAINER", "X13_SEAL",
                "UCP_05_BL_SIGNED", "UCP_06_SHIPPED_ON_BOARD"}.issubset(codes)
    elif kind == "air":
        assert "PRESENCE_AIR_WAYBILL" in codes
        freight = _codes(checks, "X18_INCOTERMS_FREIGHT")
        assert freight and freight[0]["status"] == "CRITICAL_FAIL"
        assert not _codes(checks, "PRESENCE_BILL_OF_LADING")
        assert not _codes(checks, "X13_SEAL")
        assert not _codes(checks, "UCP_05_BL_SIGNED")
        assert not _codes(checks, "UCP_06_SHIPPED_ON_BOARD")
    elif kind == "lc":
        assert _codes(checks, "UCP_01_LC_NUMBER")
        late = _codes(checks, "UCP_02_LC_DATE") or \
            _codes(checks, "UCP_16_LATEST_SHIPMENT")
        assert late and late[0]["status"] == "CRITICAL_FAIL"
        invoice_text, _ = _invoice(pages=True)
        packing_text, _ = _packing_list(pages=True)
        for text, dtype, slot in (
                (invoice_text, "INVOICE", "invoice"),
                (packing_text, "PACKING_LIST", "packing_list")):
            result = extraction_pipeline.extract_document(
                local_text=_ocr_simulation(text) if scanned else text,
                expected_doc_type=dtype, slot=slot, is_scanned=scanned)
            fields = result["fields"]
            expected = {
                "number_of_packages": "100",
                "gross_weight": "500.00",
                "net_weight": "480.00",
            }
            if slot == "invoice":
                expected["total_amount"] = "10,000.00"
            for field, value in expected.items():
                assert fields[field]["value"] == value, (slot, field, fields.get(field))
            if slot == "packing_list":
                assert fields["cbm"]["value"] == "12.50"
        assert _codes(checks, "ISBP_19_BEFORE_EXPIRY")
    elif kind == "customs":
        assert "RULE_RKC_01" in codes
        assert {"RKC_HS_CODE", "RKC_COUNTRY_OF_ORIGIN", "RKC_CERTIFICATE_ORIGIN"}.issubset(codes)
        assert errors
    else:
        assert "INSURANCE_110_CIF_CIP" in codes
        assert "RKC_HS_CODE" in codes
        insurance = _codes(checks, "INSURANCE_110_CIF_CIP")
        assert insurance[0]["status"] == "CRITICAL_FAIL"
        assert errors

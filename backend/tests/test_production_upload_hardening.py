from concurrent.futures import ThreadPoolExecutor
import sys
from threading import Lock
import time
from types import SimpleNamespace
from unittest.mock import patch

from backend.services import combined_analysis_service as commander
from backend.services import extraction_pipeline
from backend.services import vision_extractor


def test_six_document_batch_limits_active_ocr_work_to_two():
    state = {"active": 0, "maximum": 0, "gc_calls": 0}
    lock = Lock()

    def parse(*args, **kwargs):
        with lock:
            state["active"] += 1
            state["maximum"] = max(state["maximum"], state["active"])
        time.sleep(0.02)
        with lock:
            state["active"] -= 1
        return {"text": "scanned"}

    def fake_gc():
        state["gc_calls"] += 1
        return 0

    with patch.object(commander.parser, "extract_text_any", side_effect=parse), \
            patch.object(commander.gc, "collect", side_effect=fake_gc), \
            patch.object(vision_extractor, "_extract_vision_document", side_effect=parse), \
            patch.object(vision_extractor.gc, "collect", side_effect=fake_gc):
        with ThreadPoolExecutor(max_workers=6) as pool:
            parsed = list(pool.map(lambda i: commander._worker_parse(
                "scanned-%d.pdf" % i, "INVOICE"), range(6)))
        with ThreadPoolExecutor(max_workers=6) as pool:
            ocr = list(pool.map(lambda _: vision_extractor.extract_vision(
                b"scanned", "application/pdf", "INVOICE"), range(6)))

    assert all(item.get("text") == "scanned" for item in parsed)
    assert all(item.get("text") == "scanned" for item in ocr)
    assert state["maximum"] == 2
    assert state["gc_calls"] == 12


def test_pdf_pages_rasterize_at_reduced_dpi():
    rendered_dpi = []

    class Page:
        def get_pixmap(self, dpi):
            rendered_dpi.append(dpi)
            return SimpleNamespace(tobytes=lambda _fmt: b"jpeg")

    class Document:
        def __len__(self):
            return 1

        def __getitem__(self, _index):
            return Page()

        def close(self):
            pass

    fake_fitz = SimpleNamespace(open=lambda **_kwargs: Document())
    with patch.dict(sys.modules, {"fitz": fake_fitz}), \
            patch.object(vision_extractor, "_preprocess", side_effect=lambda data: data):
        pages = vision_extractor._pdf_pages(
            b"%PDF-fake", time.monotonic() + 5)

    assert pages == [(1, b"jpeg")]
    assert rendered_dpi == [120]


def test_packing_list_abbreviated_weight_headers_map_both_weight_columns():
    text = (
        "PACKING LIST\n"
        "Net Wt (KGS) | Gross Wt (KGS) | CBM\n"
        "TOTAL | 9,200.00 | 9,800.00 | 24.00\n"
    )
    fields = {}
    extraction_pipeline._t2_totals(
        fields, text, {"net_weight", "gross_weight", "cbm"})

    assert fields["net_weight"]["value"] == "9200.00"
    assert fields["gross_weight"]["value"] == "9800.00"
    assert fields["cbm"]["value"] == "24.00"


def test_bill_of_lading_invoice_reference_never_uses_bl_number():
    text = (
        "BILL OF LADING\n"
        "B/L No: MEDUPK26128810\n"
        "Booking / Invoice Ref: SHT/EXP/26-3011\n"
    )
    result = extraction_pipeline.extract_document(
        local_text=text, expected_doc_type="BILL_OF_LADING",
        slot="bill_of_lading", is_scanned=False)

    assert result["fields"]["bl_number"]["value"] == "MEDUPK26128810"
    assert result["fields"]["invoice_number"]["value"] == "SHT/EXP/26-3011"


def test_total_weight_summary_is_not_used_as_goods_description():
    text = (
        "PACKING LIST\n"
        "Description | Net Weight | Gross Weight | CBM\n"
        "100% COTTON DYED WOVEN POPLIN FABRIC | 6400.00 KGS | "
        "6750.00 KGS | 18.40 CBM\n"
        "TOTAL NET WEIGHT: 6400.00 KGS\n"
        "TOTAL GROSS WEIGHT: 6750.00 KGS\n"
        "TOTAL VOLUME: 18.40 CBM\n"
    )
    fields = {
        "goods_description": {
            "value": "Total Net Weight: 6400.00 KGS",
            "confidence": 0.99,
            "source": "test",
        }
    }

    extraction_pipeline._si_guards(
        fields, text, "PACKING_LIST", {"goods_description"})

    assert fields["goods_description"]["value"] == (
        "100% COTTON DYED WOVEN POPLIN FABRIC")


def test_primary_rkc_findings_suppress_duplicate_catalog_warnings_only():
    checks = [
        {"code": "DECLARANT_ACCURACY", "status": "CRITICAL_FAIL"},
        {"code": "WHOLLY_OBTAINED_ORIGIN", "status": "WARNING"},
        {"code": "RULE_RKC_01", "status": "WARNING"},
        {"code": "RULE_RKC_06", "status": "WARNING"},
        {"code": "RULE_RKC_01", "status": "CRITICAL_FAIL"},
    ]
    errors = [
        {"code": "RULE_RKC_01", "type": "WARNING"},
        {"code": "RULE_RKC_06", "type": "WARNING"},
        {"code": "RULE_RKC_01", "type": "CRITICAL_FAIL"},
    ]

    retained_checks, retained_errors = commander._suppress_duplicate_rkc_warnings(
        checks, errors)

    assert [item["code"] for item in retained_checks] == [
        "DECLARANT_ACCURACY", "WHOLLY_OBTAINED_ORIGIN", "RULE_RKC_01"]
    assert retained_errors == [{"code": "RULE_RKC_01", "type": "CRITICAL_FAIL"}]

import sys; sys.path.insert(0, ".")
from backend.services.cross_matcher import run_cross_match as R, num, fuzzy_grade
def doc(**kw): return {k: {"value": v} for k, v in kw.items()}
def st(r): return {c["code"]: c["status"] for c in r["checks"]}
assert num("1.234,56") == 1234.56 and num("12,500.00") == 12500.0
assert fuzzy_grade("ABC TRADING CO LTD", "ABC TRADING COMPANY LIMITED")[0] == "PASS"
r = st(R({"invoice": doc(gross_weight="12.5 MT"), "packing_list": doc(gross_weight="12500 KGS"), "bill_of_lading": doc(gross_weight="12,500.00 KG")}))
assert r["X08_GROSS_WEIGHT"] == "PASS", r
r = st(R({"invoice": doc(port_of_loading="KARACHI"), "packing_list": doc(port_of_loading="KARACHI PORT"), "bill_of_lading": doc(port_of_loading="Karachi, Pakistan")}))
assert r["X06_POL"] == "PASS", r
r = st(R({"invoice": doc(invoice_date="2026-06-20"), "bill_of_lading": doc(bl_date="05/06/2026")}))
assert r["X05_DATE_HIERARCHY"] == "WARNING", r
r = st(R({"invoice": doc(hs_code="8471"), "packing_list": doc(hs_code="847130")}))
assert r["X16_HS_CODE"] == "PASS", r
r = st(R({"invoice": doc(hs_code="847190"), "packing_list": doc(hs_code="847130")}))
assert r["X16_HS_CODE"] == "CRITICAL_FAIL", r
r = st(R({"packing_list": doc(container_number="MSKU1234567, MSKU7654321"), "bill_of_lading": doc(container_number="MSKU1234567")}))
assert r["X12_CONTAINER"] == "PASS", r
r = st(R({"packing_list": doc(voyage_number="V.245E"), "bill_of_lading": doc(voyage_number="245E")}))
assert r["X14_VOYAGE"] == "PASS", r
r = st(R({"invoice": doc(quantity="300", line_items=[{"quantity": 100}, {"quantity": 200}]), "packing_list": doc(quantity="500 CARTONS")}))
assert r["QUANTITY_CONSISTENCY"] == "PASS", r
r = st(R({"packing_list": doc(cbm="10.0"), "bill_of_lading": doc(cbm="10.5")}))
assert r["X11_CBM"] == "WARNING", r
r = st(R({"packing_list": doc(cbm="10.0"), "bill_of_lading": doc(cbm="12.0")}))
assert r["X11_CBM"] == "CRITICAL_FAIL", r
r = st(R({"packing_list": doc(net_weight="13000 KGS", gross_weight="12500 KGS"), "bill_of_lading": doc(net_weight="13000 KGS", gross_weight="12500 KGS")}))
assert r["X09_NET_WEIGHT"] == "CRITICAL_FAIL", r
r = st(R({"packing_list": doc(number_of_packages="500 CARTONS"), "bill_of_lading": doc(number_of_packages="500 CTNS")}))
assert r["X10_PACKAGE_COUNT"] == "PASS", r
r = st(R({"packing_list": doc(number_of_packages="500 CARTONS"), "bill_of_lading": doc(number_of_packages="500 PALLETS")}))
assert r["X10_PACKAGE_COUNT"] == "WARNING", r
r = R({"invoice": doc(seller_name="ABC TRADING CO LTD"), "packing_list": doc(seller_name="ABC TRADING COMPANY LIMITED"), "bill_of_lading": doc(shipper="ABC TRADING CO LTD")})
assert sum(1 for c in r["checks"] if c["code"] == "X01_SHIPPER") == 1, r["checks"]
print("[OK] all verify cases passed")
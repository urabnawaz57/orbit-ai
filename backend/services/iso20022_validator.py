# File: backend/services/iso20022_validator.py
# Purpose: ISO 20022 XSD validation (pain.001 + pacs.008) with XXE defense
# Version: 1.0.1

import io
import logging
from xml.etree import ElementTree as ET

logger = logging.getLogger(__name__)

try:
    import xmlschema
    XMLSCHEMA_AVAILABLE = True
except ImportError:
    XMLSCHEMA_AVAILABLE = False
    xmlschema = None

try:
    from defusedxml.ElementTree import fromstring as safe_fromstring
    DEFUSED_AVAILABLE = True
except ImportError:
    DEFUSED_AVAILABLE = False
    safe_fromstring = None


PAIN001_XSD = '<?xml version="1.0" encoding="UTF-8"?><xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"><xs:element name="Document"><xs:complexType><xs:sequence><xs:element name="CstmrCdtTrfInitn"><xs:complexType><xs:sequence><xs:element name="GrpHdr"><xs:complexType><xs:sequence><xs:element name="MsgId" type="xs:string"/><xs:element name="CreDtTm" type="xs:string"/><xs:element name="NbOfTxs" type="xs:string"/><xs:element name="CtrlSum" type="xs:decimal"/></xs:sequence></xs:complexType></xs:element><xs:element name="PmtInf"><xs:complexType><xs:sequence><xs:element name="PmtInfId" type="xs:string"/><xs:element name="PmtMtd" type="xs:string"/><xs:element name="ReqdExctnDt" type="xs:date"/><xs:element name="Dbtr"><xs:complexType><xs:sequence><xs:element name="Nm" type="xs:string"/></xs:sequence></xs:complexType></xs:element><xs:element name="DbtrAcct"><xs:complexType><xs:sequence><xs:element name="Id"><xs:complexType><xs:sequence><xs:element name="IBAN" type="xs:string"/></xs:sequence></xs:complexType></xs:element></xs:sequence></xs:complexType></xs:element><xs:element name="CdtTrfTxInf"><xs:complexType><xs:sequence><xs:element name="PmtId"><xs:complexType><xs:sequence><xs:element name="EndToEndId" type="xs:string"/></xs:sequence></xs:complexType></xs:element><xs:element name="Amt"><xs:complexType><xs:sequence><xs:element name="InstdAmt"><xs:complexType><xs:simpleContent><xs:extension base="xs:decimal"><xs:attribute name="Ccy" type="xs:string" use="required"/></xs:extension></xs:simpleContent></xs:complexType></xs:element></xs:sequence></xs:complexType></xs:element><xs:element name="Cdtr"><xs:complexType><xs:sequence><xs:element name="Nm" type="xs:string"/></xs:sequence></xs:complexType></xs:element><xs:element name="CdtrAcct"><xs:complexType><xs:sequence><xs:element name="Id"><xs:complexType><xs:sequence><xs:element name="IBAN" type="xs:string"/></xs:sequence></xs:complexType></xs:element></xs:sequence></xs:complexType></xs:element><xs:element name="RmtInf" minOccurs="0"><xs:complexType><xs:sequence><xs:element name="Ustrd" type="xs:string" minOccurs="0"/></xs:sequence></xs:complexType></xs:element></xs:sequence></xs:complexType></xs:element></xs:sequence></xs:complexType></xs:element></xs:sequence></xs:complexType></xs:element></xs:sequence></xs:complexType></xs:element></xs:schema>'

PACS008_XSD = '<?xml version="1.0" encoding="UTF-8"?><xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"><xs:element name="Document"><xs:complexType><xs:sequence><xs:element name="FIToFICstmrCdtTrf"><xs:complexType><xs:sequence><xs:element name="GrpHdr"><xs:complexType><xs:sequence><xs:element name="MsgId" type="xs:string"/><xs:element name="CreDtTm" type="xs:string"/><xs:element name="NbOfTxs" type="xs:string"/><xs:element name="SttlmInf" type="xs:anyType"/></xs:sequence></xs:complexType></xs:element><xs:element name="CdtTrfTxInf"><xs:complexType><xs:sequence><xs:element name="PmtId"><xs:complexType><xs:sequence><xs:element name="InstrId" type="xs:string" minOccurs="0"/><xs:element name="EndToEndId" type="xs:string"/><xs:element name="TxId" type="xs:string" minOccurs="0"/></xs:sequence></xs:complexType></xs:element><xs:element name="IntrBkSttlmAmt"><xs:complexType><xs:simpleContent><xs:extension base="xs:decimal"><xs:attribute name="Ccy" type="xs:string" use="required"/></xs:extension></xs:simpleContent></xs:complexType></xs:element><xs:element name="IntrBkSttlmDt" type="xs:date"/><xs:element name="Dbtr"><xs:complexType><xs:sequence><xs:element name="Nm" type="xs:string"/></xs:sequence></xs:complexType></xs:element><xs:element name="DbtrAcct"><xs:complexType><xs:sequence><xs:element name="Id"><xs:complexType><xs:sequence><xs:element name="IBAN" type="xs:string"/></xs:sequence></xs:complexType></xs:element></xs:sequence></xs:complexType></xs:element><xs:element name="Cdtr"><xs:complexType><xs:sequence><xs:element name="Nm" type="xs:string"/></xs:sequence></xs:complexType></xs:element><xs:element name="CdtrAcct"><xs:complexType><xs:sequence><xs:element name="Id"><xs:complexType><xs:sequence><xs:element name="IBAN" type="xs:string"/></xs:sequence></xs:complexType></xs:element></xs:sequence></xs:complexType></xs:element></xs:sequence></xs:complexType></xs:element></xs:sequence></xs:complexType></xs:element></xs:sequence></xs:complexType></xs:element></xs:schema>'


_PAIN001_SCHEMA = None
_PACS008_SCHEMA = None


def _get_pain001_schema():
    global _PAIN001_SCHEMA
    if _PAIN001_SCHEMA is None and XMLSCHEMA_AVAILABLE:
        try:
            _PAIN001_SCHEMA = xmlschema.XMLSchema(io.StringIO(PAIN001_XSD))
        except Exception as exc:
            logger.warning("pain001_schema_compile_failed: %s", exc)
            _PAIN001_SCHEMA = False
    return _PAIN001_SCHEMA if _PAIN001_SCHEMA else None


def _get_pacs008_schema():
    global _PACS008_SCHEMA
    if _PACS008_SCHEMA is None and XMLSCHEMA_AVAILABLE:
        try:
            _PACS008_SCHEMA = xmlschema.XMLSchema(io.StringIO(PACS008_XSD))
        except Exception as exc:
            logger.warning("pacs008_schema_compile_failed: %s", exc)
            _PACS008_SCHEMA = False
    return _PACS008_SCHEMA if _PACS008_SCHEMA else None


MAX_XML_BYTES = 5 * 1024 * 1024


def _empty_report(message_type=None):
    return {
        "message_type": message_type,
        "well_formed": False,
        "structural_ok": False,
        "xsd_validated": False,
        "xsd_level": "none",
        "xmlschema_available": XMLSCHEMA_AVAILABLE,
        "defusedxml_available": DEFUSED_AVAILABLE,
        "errors": [],
        "warnings": [],
        "ok": False,
    }


def safe_parse(xml_bytes):
    if not xml_bytes:
        return None, "empty_xml"
    if len(xml_bytes) > MAX_XML_BYTES:
        return None, "xml_too_large"
    if b"<!DOCTYPE" in xml_bytes.upper():
        return None, "doctype_forbidden"
    if b"<!ENTITY" in xml_bytes.upper():
        return None, "entity_forbidden"
    try:
        if DEFUSED_AVAILABLE:
            root = safe_fromstring(xml_bytes)
        else:
            root = ET.fromstring(xml_bytes)
        return root, None
    except ET.ParseError as exc:
        return None, "parse_error: " + str(exc)
    except Exception as exc:
        return None, "parse_error: " + str(exc)[:200]


def _local_name(tag):
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _child_names(root):
    return [_local_name(c.tag) for c in list(root)]


PAIN001_ORDER = {
    "Document": ["CstmrCdtTrfInitn"],
    "CstmrCdtTrfInitn": ["GrpHdr", "PmtInf"],
    "GrpHdr": ["MsgId", "CreDtTm", "NbOfTxs", "CtrlSum"],
    "PmtInf": ["PmtInfId", "PmtMtd", "ReqdExctnDt", "Dbtr", "DbtrAcct", "CdtTrfTxInf"],
    "Dbtr": ["Nm"],
    "DbtrAcct": ["Id"],
    "CdtTrfTxInf": ["PmtId", "Amt", "Cdtr", "CdtrAcct"],
    "PmtId": ["EndToEndId"],
    "Amt": ["InstdAmt"],
    "Cdtr": ["Nm"],
    "CdtrAcct": ["Id"],
}

PACS008_ORDER = {
    "Document": ["FIToFICstmrCdtTrf"],
    "FIToFICstmrCdtTrf": ["GrpHdr", "CdtTrfTxInf"],
    "GrpHdr": ["MsgId", "CreDtTm", "NbOfTxs", "SttlmInf"],
    "CdtTrfTxInf": ["PmtId", "IntrBkSttlmAmt", "IntrBkSttlmDt", "Dbtr", "DbtrAcct", "Cdtr", "CdtrAcct"],
    "PmtId": ["EndToEndId"],
    "Dbtr": ["Nm"],
    "DbtrAcct": ["Id"],
    "Cdtr": ["Nm"],
    "CdtrAcct": ["Id"],
}


def _structural_validate(root, order_map):
    errors = []

    def walk(node, path=""):
        name = _local_name(node.tag)
        if name not in order_map:
            return
        expected = order_map[name]
        actual = _child_names(node)
        for req in expected:
            if req not in actual:
                errors.append("missing_" + (path + "/" if path else "") + req)
        present_expected = [e for e in actual if e in expected]
        if present_expected != [e for e in expected if e in actual]:
            errors.append("wrong_order_at_" + (path or name))
        for child in node:
            child_name = _local_name(child.tag)
            if child_name in order_map:
                walk(child, (path + "/" if path else "") + child_name)

    walk(root)

    def check_attrs(node):
        name = _local_name(node.tag)
        if name in ("InstdAmt", "IntrBkSttlmAmt"):
            if "Ccy" not in node.attrib:
                errors.append("missing_Ccy_attribute_at_" + name)
        for child in node:
            check_attrs(child)
    check_attrs(root)

    return errors


def _validation_report(xml_bytes, order_map, schema_getter, message_type):
    report = _empty_report(message_type)

    root, err = safe_parse(xml_bytes)
    if err:
        report["errors"].append(err)
        return report
    report["well_formed"] = True

    structural_errors = _structural_validate(root, order_map)
    if structural_errors:
        report["errors"].extend(structural_errors)
    else:
        report["structural_ok"] = True

    schema = schema_getter()
    if schema is not None:
        try:
            xmlschema.validate(io.BytesIO(xml_bytes), schema)
            report["xsd_validated"] = True
            report["xsd_level"] = "minimal_subset"
        except Exception as exc:
            report["errors"].append("xsd_error: " + str(exc)[:200])
            report["xsd_level"] = "minimal_subset"
    else:
        report["warnings"].append("xmlschema_not_installed_or_schema_failed")

    report["ok"] = (
        report["well_formed"]
        and report["structural_ok"]
        and report["xsd_validated"]
    )
    return report


def validate_pain001(xml_bytes):
    if not isinstance(xml_bytes, (bytes, bytearray)):
        raise ValueError("xml_bytes_required")
    return _validation_report(xml_bytes, PAIN001_ORDER,
                              _get_pain001_schema, "pain.001.001.03")


def validate_pacs008(xml_bytes):
    if not isinstance(xml_bytes, (bytes, bytearray)):
        raise ValueError("xml_bytes_required")
    return _validation_report(xml_bytes, PACS008_ORDER,
                              _get_pacs008_schema, "pacs.008.001.08")


def validate_auto(xml_bytes):
    root, err = safe_parse(xml_bytes)
    if err:
        report = _empty_report()
        report["errors"].append(err)
        return report
    names = _child_names(root)
    if "CstmrCdtTrfInitn" in names:
        return validate_pain001(xml_bytes)
    if "FIToFICstmrCdtTrf" in names:
        return validate_pacs008(xml_bytes)
    report = _empty_report()
    report["well_formed"] = True
    report["errors"].append("unknown_message_type")
    return report
import re

PORT_MAPPING = {
    "jebel ali": "UAE", "shanghai": "CN", "ningbo": "CN", "shenzhen": "CN",
    "los angeles": "US", "new york": "US", "hamburg": "DE", "rotterdam": "NL",
    "felixstowe": "UK", "karachi": "PK", "port qasim": "PK", "mumbai": "IN",
    "jeddah": "SA", "dammam": "SA", "singapore": "SG", "busan": "KR",
    "tokyo": "JP", "yokohama": "JP", "vancouver": "CA", "montreal": "CA"
}

def resolve_countries(extracted_data: dict, raw_text: str) -> dict:
    inv = extracted_data.get("invoice", {})
    bl = extracted_data.get("bill_of_lading", {})
    
    def get_val(doc, key):
        v = doc.get(key, {})
        return str(v.get("value", "")).strip() if isinstance(v, dict) else ""
        
    origin = get_val(inv, "country_of_origin").upper()
    dest = get_val(bl, "port_of_discharge").upper() or get_val(inv, "destination_country").upper()
    
    # 1. Resolve Port Names to Countries
    port_loading = get_val(bl, "port_of_loading").lower()
    if not origin or len(origin) > 3:
        for port, country in PORT_MAPPING.items():
            if port in port_loading:
                origin = country
                break
                
    port_discharge = get_val(bl, "port_of_discharge").lower()
    if not dest or len(dest) > 3:
        for port, country in PORT_MAPPING.items():
            if port in port_discharge:
                dest = country
                break

    # 2. Extract Transit Countries from raw text
    transit = []
    # (Simple heuristic: look for keywords like 'Via' or 'Transit')
    transit_match = re.search(r'(?:via|transit)\s*[:\-]?\s*([A-Za-z\s]+)', raw_text, re.IGNORECASE)
    if transit_match:
        transit_text = transit_match.group(1).upper()
        for country in ["CN", "UAE", "PK", "IN", "SG", "MY"]:
            if country in transit_text:
                transit.append(country)
                
    return {"origin": origin or "UNKNOWN", "destination": dest or "UNKNOWN", "transit": transit}

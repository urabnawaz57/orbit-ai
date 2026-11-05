def get_active_sanctions_lists(origin: str, dest: str, transit: list) -> list:
    active_lists = ["OFAC"] # US is always active by default for global trade
    
    route = [origin, dest] + transit
    if any(c in route for c in ["EU", "DE", "NL", "FR"]):
        active_lists.append("EU")
    if any(c in route for c in ["UK", "GB"]):
        active_lists.append("UK")
    if any(c in route for c in ["CN", "CHINA"]):
        active_lists.append("MOFCOM")
        
    return list(set(active_lists)) # Remove duplicates

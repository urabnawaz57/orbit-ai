import json
import os
from datetime import datetime, timedelta

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "..", "user_subscription.json")

def get_user_status(user_id="default_user"):
    if not os.path.exists(DB_PATH):
        # Auto-activate a Business plan for 30 days so testing works out of the box
        expiry_date = (datetime.now() + timedelta(days=30)).isoformat()
        default_status = {
            "plan": "Business", 
            "limit": 1000, 
            "used": 0, 
            "expiry": expiry_date, 
            "active": True
        }
        save_user_status(user_id, default_status)
        return default_status
    with open(DB_PATH, "r") as f:
        db = json.load(f)
    return db.get(user_id, {"plan": "Starter", "limit": 10, "used": 0, "expiry": None, "active": False})

def save_user_status(user_id, data):
    db = {}
    if os.path.exists(DB_PATH):
        with open(DB_PATH, "r") as f:
            try: db = json.load(f)
            except: pass
    db[user_id] = data
    with open(DB_PATH, "w") as f:
        json.dump(db, f, indent=4)

def calculate_billing(plan_type, invoices_used, extra_users=0, billing_cycle="monthly", is_custom=False, custom_invoices=0, custom_users=1):
    plans = {
        "starter": {"base_price": 0, "included_invoices": 10, "included_users": 1},
        "pro": {"base_price": 49, "included_invoices": 100, "included_users": 1},
        "business": {"base_price": 499, "included_invoices": 1000, "included_users": 2}, # Updated to 2 users
        "enterprise": {"base_price": 4999, "included_invoices": 10000, "included_users": 10}
    }
    
    if is_custom:
        invoice_cost = custom_invoices * 0.49
        user_cost = custom_users * 10
        discount = invoice_cost * 0.10 if custom_invoices > 1000 else 0
        total = invoice_cost - discount + user_cost
        return {"total": round(total, 2), "discount": round(discount, 2), "limit": custom_invoices, "users": custom_users}
    
    plan = plans.get(plan_type.lower(), plans["starter"])
    overage = max(0, invoices_used - plan["included_invoices"])
    overage_cost = overage * 0.49
    discount = overage_cost * 0.10 if invoices_used > 1000 else 0
    extra_user_cost = max(0, extra_users - plan["included_users"]) * 10
    
    total = plan["base_price"] + (overage_cost - discount) + extra_user_cost
    if billing_cycle == "yearly":
        total = total * 10
        
    return {"total": round(total, 2), "discount": round(discount, 2), "limit": plan["included_invoices"], "users": plan["included_users"]}

def process_payment_and_lock(user_id, plan_name, total_amount, limit, users):
    # Simulate Stripe: Payment must be > 0 (or 0 for free)
    if total_amount >= 0:
        expiry_date = (datetime.now() + timedelta(days=30)).isoformat()
        status = {
            "plan": plan_name,
            "limit": limit,
            "used": get_user_status(user_id).get("used", 0),
            "expiry": expiry_date,
            "active": True
        }
        save_user_status(user_id, status)
        return True
    return False

def check_analyze_lock(user_id="default_user"):
    status = get_user_status(user_id)
    if not status.get("active"):
        return True, "Subscription expired. Please renew."
    
    expiry = status.get("expiry")
    if expiry and datetime.now() > datetime.fromisoformat(expiry):
        status["active"] = False
        save_user_status(user_id, status)
        return True, "Subscription expired. Please renew."
        
    if status.get("used", 0) >= status.get("limit", 10):
        return True, f"Limit reached ({status.get('limit')}). Please upgrade to continue."
        
    return False, ""

def increment_usage(user_id="default_user"):
    status = get_user_status(user_id)
    status["used"] = status.get("used", 0) + 1
    save_user_status(user_id, status)

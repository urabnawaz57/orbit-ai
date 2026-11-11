import getpass
import os
import bcrypt
from dotenv import load_dotenv
from supabase import create_client

load_dotenv()
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY")

def change_password():
    print("\n--- ORBIT AI: ADMIN PASSWORD CHANGER ---")
    email = input("Enter Admin Email to update: ").strip()
    new_pass = getpass.getpass("Enter NEW password: ")
    confirm = getpass.getpass("Confirm NEW password: ")
    
    if new_pass != confirm:
        print("Error: Passwords do not match.")
        return
        
    try:
        password_bytes = new_pass.encode('utf-8')[:72]
        hashed = bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode('utf-8')
        
        supabase = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)
        
        check = supabase.table('admin_users').select('id').eq('email', email).execute()
        if not check.data:
            print("Error: Admin email not found.")
            return
            
        supabase.table('admin_users').update({"password_hash": hashed}).eq('email', email).execute()
        print("✅ Success! Password updated securely.")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    change_password()

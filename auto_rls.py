import os
import psycopg2
from urllib.parse import urlparse

print("--- SUPABASE RLS ACTIVATION ---")
print("Apna Supabase Database Password dalein (woh jo apne project banate waqt set kiya tha):")
db_password = input("Password: ")

# Extract project ID from the URL in .env
env_path = ".env"
supabase_url = ""
if os.path.exists(env_path):
    with open(env_path, "r") as f:
        for line in f:
            if line.startswith("SUPABASE_URL="):
                supabase_url = line.strip().split("=")[1]
                break

if not supabase_url:
    print("[ERROR] SUPABASE_URL not found in .env")
    exit()

project_id = supabase_url.replace("https://", "").split(".")[0]
db_host = f"db.{project_id}.supabase.co"
db_user = "postgres"
db_name = "postgres"

print(f"[INFO] Connecting to {db_host}...")

try:
    conn = psycopg2.connect(
        host=db_host,
        database=db_name,
        user=db_user,
        password=db_password,
        port="5432"
    )
    conn.autocommit = True
    cursor = conn.cursor()
    
    print("[INFO] Enabling RLS on 'trade_data' table...")
    # Table name might be different, assuming 'trade_data' or similar
    # We will run a script that finds all tables and enables RLS
    cursor.execute("""
        DO $$ 
        DECLARE 
            r RECORD;
        BEGIN
            FOR r IN (SELECT tablename FROM pg_tables WHERE schemaname = 'public') LOOP
                EXECUTE 'ALTER TABLE ' || quote_ident(r.tablename) || ' ENABLE ROW LEVEL SECURITY;';
                EXECUTE 'CREATE POLICY "Service Role Full Access" ON ' || quote_ident(r.tablename) || ' FOR ALL USING (auth.role() = ''service_role'');';
            END LOOP;
        END $$;
    """)
    
    print("[OK] RLS Enabled successfully on all tables!")
    print("[OK] Only authenticated backend (service_role) can read/write data.")
    conn.close()

except Exception as e:
    print(f"[ERROR] Could not connect to DB: {e}")
    print("Make sure you entered the correct Database Password and not the API key.")

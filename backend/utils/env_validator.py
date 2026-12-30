
import os
import logging

logger = logging.getLogger(__name__)

def validate_env():
    required = ["SUPABASE_URL", "SUPABASE_KEY", "OPENROUTER_API_KEY"]
    missing = []
    for var in required:
        if not os.getenv(var):
            missing.append(var)
    if missing:
        logger.warning("MISSING ENV VARS: %s", missing)
        # Do not crash for local testing, but in production use sys.exit(1)

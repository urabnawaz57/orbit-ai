import logging
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from backend.core.limiter import limiter

from backend.api import (
    ai_trade_integration, download, superadmin, user_system, dashboard, admin_payments, compliance, auth
)

logger = logging.getLogger(__name__)
app = FastAPI(title="Orbit AI Fortress", docs_url=None, redoc_url=None)

# 1. Rate Limiting
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

# 2. Strict CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "https://yourdomain.com"],
    allow_credentials=True, # Must be True for HttpOnly Cookies
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

# 3. Advanced Security Headers & Middleware
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    
    # Prevent Clickjacking (No Iframes)
    response.headers["X-Frame-Options"] = "DENY"
    # Prevent MIME Sniffing
    response.headers["X-Content-Type-Options"] = "nosniff"
    # Force HTTPS
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    # Content Security Policy (Blocks malicious scripts and inline XSS)
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; object-src 'none';"
    
    return response

# 4. Global Exception Handler (Hides Python Tracebacks)
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"[FORTRESS ALERT] Unhandled Error at {request.url.path}: {str(exc)}")
    return JSONResponse(
        status_code=500,
        content={"error": "Security Policy Violation or Internal Error."}
    )

# 5. Routers
app.include_router(auth.router, prefix="/api/auth", tags=["Auth"]) # Login route added below
app.include_router(ai_trade_integration.router, prefix="/api/ai-trade-integration")
app.include_router(download.router)
app.include_router(superadmin.router, prefix="/api/superadmin")
app.include_router(user_system.router, prefix="/api/user")
app.include_router(dashboard.router, prefix="/api/dashboard-stats")
app.include_router(admin_payments.router, prefix="/api/admin")
app.include_router(compliance.router, prefix="/api/compliance")

@app.get("/")
def read_root():
    return {"status": "ok", "security": "locked"}

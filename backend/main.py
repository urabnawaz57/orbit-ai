import logging
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from backend.core.limiter import limiter
from backend.api import (
    ai_trade_integration, download, superadmin, 
    user_system, dashboard, admin_payments, compliance, admin_auth
)

logger = logging.getLogger(__name__)
app = FastAPI(title="Orbit AI", docs_url=None, redoc_url=None)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

# =====================================================================
# FIX: Pure CORS (No custom middleware to block OPTIONS)
# =====================================================================
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "https://orbit-ai-app-brown.vercel.app",
        "https://orbit-ai-1k079270-umair-a5d3.vercel.app",
        "https://orbit-ai-4h6thbser-umair-a5d3.vercel.app",`n        "https://orbit-ai-ovr88ksce-umair-a5d3.vercel.app",`n        "https://.*\.vercel\.app"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error(f"[CRITICAL] Path: {request.url.path} | Error: {str(exc)}")
    return JSONResponse(status_code=500, content={"error": "Internal Server Error."})

app.include_router(admin_auth.router, prefix="/api/admin", tags=["Admin Auth"])
app.include_router(ai_trade_integration.router, prefix="/api/ai-trade-integration")
app.include_router(download.router)
app.include_router(superadmin.router, prefix="/api/superadmin")
app.include_router(user_system.router, prefix="/api/user")
app.include_router(dashboard.router, prefix="/api/dashboard-stats")
app.include_router(admin_payments.router, prefix="/api/admin")
app.include_router(compliance.router, prefix="/api/compliance")

@app.on_event("startup")
async def startup_event():
    logger.info("Orbit AI Backend Started Securely.")

@app.get("/")
def read_root():
    return {"status": "ok", "message": "Server is awake and ready!"}

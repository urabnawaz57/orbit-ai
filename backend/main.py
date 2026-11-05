from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from backend.api import ai_trade_integration


from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

limiter = Limiter(key_func=get_remote_address)

app = FastAPI(title="Orbit AI Backend")
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# CORS Middleware - Allow specific origins only
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "https://yourdomain.com"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include Routers
app.include_router(ai_trade_integration.router, prefix="/api/ai-trade-integration")

# Startup Event
@app.on_event("startup")
async def startup_event():
    from backend.services import enterprise_data_guardian, international_data_loader
    enterprise_data_guardian.start_guardian()
    international_data_loader.warmup()

# Root Route
@app.get("/")
def read_root():
    return {"status": "ok"}
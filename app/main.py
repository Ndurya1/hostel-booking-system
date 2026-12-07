import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.config import settings
from app.errors import DomainError
from app.hostels.routes import router as hostels_router
from app.payments.routes import router as payments_router
from app.reservations.routes import router as reservations_router
from app.reservations.service import run_expiry_loop


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Background sweeper: PENDING reservations past expires_at become EXPIRED.
    sweeper = asyncio.create_task(run_expiry_loop())
    yield
    sweeper.cancel()


app = FastAPI(
    title="payment intergration API",
    version="1.0.0",
    description="daraja payments intergration learning sprint",
    lifespan=lifespan,
)


@app.exception_handler(DomainError)
async def domain_error_handler(request: Request, exc: DomainError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


app.include_router(payments_router, prefix="/payments", tags=["payments"])
app.include_router(hostels_router, prefix="/hostels", tags=["hostels"])
app.include_router(reservations_router, prefix="/reservations", tags=["reservations"])


@app.get("/health")
async def health_check():
    return {
        "status": "ok",
        "service": "fleet-api",
        "cors_origins": settings.allowed_origins,
    }

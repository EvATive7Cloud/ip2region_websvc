"""
IP2Region Web Service
A FastAPI-based IP geolocation query service
"""

import ipaddress
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import ip2region.searcher as xdb
import ip2region.util
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from loguru import logger
from pydantic import BaseModel, Field

# Load environment variables
load_dotenv()

# Environment configuration
APP_ENV = os.getenv("APP_ENV", "production")
PORT = int(os.getenv("PORT", "36186"))


def parse_tokens(token_str: str | None) -> set[str]:
    """Parse comma-separated token string into a set"""
    if not token_str:
        return set()
    return {t.strip() for t in token_str.split(",") if t.strip()}


# Load tokens based on environment
API_TOKENS: set[str] = (
    parse_tokens(os.getenv("API_TOKEN_DEV"))
    if APP_ENV == "development"
    else parse_tokens(os.getenv("API_TOKEN_PROD"))
)

# Logging configuration
LOG_DIR = Path("runtime/logs")
LOG_DIR.mkdir(exist_ok=True)

# Remove default handler
logger.remove()

# Console output
logger.add(
    sys.stderr,
    format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>",
    level="INFO",
)

# File output (rotate: 10MB or daily)
logger.add(
    LOG_DIR / "app.log",
    rotation="10 MB",
    retention="30 days",
    compression="gz",
    format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{function}:{line} - {message}",
    level="INFO",
)

logger.add(
    LOG_DIR / "app.log",
    rotation="00:00",
    retention="30 days",
    compression="gz",
    format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{function}:{line} - {message}",
    level="INFO",
)


# ============== IP Location Service ==============


class IPLocationService:
    """IP geolocation query service, supports IPv4 and IPv6"""

    def __init__(
        self,
        ipv4_db_path: str | Path = "runtime/asset/ip2region_v4.xdb",
        ipv6_db_path: str | Path = "runtime/asset/ip2region_v6.xdb",
    ):
        self.ipv4_db_path = Path(ipv4_db_path)
        self.ipv6_db_path = Path(ipv6_db_path)
        self.ipv4_searcher: xdb.Searcher | None = None
        self.ipv6_searcher: xdb.Searcher | None = None
        self._initialize_searchers()

    def _initialize_searchers(self) -> None:
        """Initialize IPv4 and IPv6 searchers"""
        self.ipv4_searcher = self._create_searcher(
            self.ipv4_db_path, ip2region.util.IPv4, "IPv4"
        )
        self.ipv6_searcher = self._create_searcher(
            self.ipv6_db_path, ip2region.util.IPv6, "IPv6"
        )

    def _create_searcher(
        self, db_path: Path, version: int, ip_type: str
    ) -> xdb.Searcher | None:
        """Create searcher"""
        try:
            if not db_path.exists():
                logger.error(f"{ip_type} database file not found: {db_path}")
                return None

            c_buffer = ip2region.util.load_content_from_file(str(db_path))
            logger.info(f"Successfully loaded {ip_type} database: {db_path}")

            searcher = xdb.new_with_buffer(version, c_buffer)
            logger.info(f"Successfully created {ip_type} searcher")
            return searcher

        except Exception as e:
            logger.error(f"Failed to create {ip_type} searcher: {e}")
            return None

    def _detect_ip_version(self, ip: str) -> int | None:
        """Detect IP address version, returns 4 or 6, None if invalid"""
        try:
            return ipaddress.ip_address(ip).version
        except ValueError:
            logger.warning(f"Invalid IP address: {ip}")
            return None

    def _parse_region(self, region: str) -> dict[str, str]:
        """Parse region string into dictionary"""
        parts = region.split("|")
        # Pad to 5 fields
        while len(parts) < 5:
            parts.append("")

        country = parts[0] if parts[0] != "0" else ""
        province = parts[1] if parts[1] != "0" else ""
        city = parts[2] if parts[2] != "0" else ""
        isp = parts[3] if parts[3] != "0" else ""
        country_code = parts[4] if parts[4] != "0" else ""

        # Generate formatted summary: China(CN) Inner Mongolia Hohhot Telecom
        summary_parts = []
        if country:
            if country_code:
                summary_parts.append(f"{country}({country_code})")
            else:
                summary_parts.append(country)
        if province:
            summary_parts.append(province)
        if city:
            summary_parts.append(city)
        if isp:
            summary_parts.append(isp)
        summary = " ".join(summary_parts)

        return {
            "country": country,
            "province": province,
            "city": city,
            "isp": isp,
            "country_code": country_code,
            "summary": summary,
        }

    def search(self, ip: str) -> dict[str, str] | None:
        """Query IP address geolocation, returns parsed dictionary"""
        ip_version = self._detect_ip_version(ip)
        if ip_version is None:
            return None

        if ip_version == 4:
            searcher = self.ipv4_searcher
            ip_type = "IPv4"
        else:
            searcher = self.ipv6_searcher
            ip_type = "IPv6"

        if searcher is None:
            logger.error(f"{ip_type} searcher not initialized")
            return None

        try:
            region = searcher.search(ip)
            result = self._parse_region(region)
            logger.info(
                f"Query success - IP: {ip} ({ip_type}), location: {result['summary']}"
            )
            return result
        except Exception as e:
            logger.error(f"Query failed - IP: {ip} ({ip_type}), error: {e}")
            return None

    def close(self) -> None:
        """Close searchers and release resources"""
        if self.ipv4_searcher:
            try:
                self.ipv4_searcher.close()
                logger.info("IPv4 searcher closed")
            except Exception as e:
                logger.error(f"Failed to close IPv4 searcher: {e}")

        if self.ipv6_searcher:
            try:
                self.ipv6_searcher.close()
                logger.info("IPv6 searcher closed")
            except Exception as e:
                logger.error(f"Failed to close IPv6 searcher: {e}")


# ============== FastAPI Application ==============

# Global service instance
ip_service: IPLocationService | None = None

# Bearer Token authentication
security = HTTPBearer()


def verify_token(credentials: HTTPAuthorizationCredentials = Depends(security)) -> str:
    """Verify Bearer Token"""
    if credentials.credentials not in API_TOKENS:
        logger.warning("Invalid token access attempt")
        raise HTTPException(status_code=401, detail="Invalid token")
    return credentials.credentials


# Response model - Region info
class RegionInfo(BaseModel):
    country: str = Field(..., description="Country")
    province: str = Field(..., description="Province/State")
    city: str = Field(..., description="City")
    isp: str = Field(..., description="ISP")
    country_code: str = Field(..., description="Country code")
    summary: str = Field(
        ...,
        description="Formatted summary, e.g.: China(CN) Inner Mongolia Hohhot Telecom",
    )


# Response model - Single query
class IPResponse(BaseModel):
    ip: str = Field(..., description="Queried IP address")
    region: RegionInfo = Field(..., description="Geolocation info")


class ErrorResponse(BaseModel):
    detail: str = Field(..., description="Error details")


# Request/Response model - Batch query
class BatchIPRequest(BaseModel):
    ips: list[str] = Field(
        ...,
        min_length=1,
        max_length=100,
        description="List of IP addresses to query, max 100",
    )


class BatchIPResultItem(BaseModel):
    ip: str = Field(..., description="Queried IP address")
    region: RegionInfo | None = Field(
        None, description="Geolocation info, null if query failed"
    )
    success: bool = Field(..., description="Whether query succeeded")
    error: str | None = Field(None, description="Error message, null if success")


class BatchIPResponse(BaseModel):
    total: int = Field(..., description="Total number of IPs requested")
    success_count: int = Field(..., description="Number of successful queries")
    failed_count: int = Field(..., description="Number of failed queries")
    results: list[BatchIPResultItem] = Field(..., description="Query results list")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifecycle management"""
    global ip_service

    logger.info(f"Starting IP2Region Web Service (env: {APP_ENV})")

    # Initialize IP query service
    ip_service = IPLocationService()
    logger.info("IP query service initialized")

    yield

    # Close service
    if ip_service:
        ip_service.close()
        logger.info("IP query service closed")


# Create FastAPI application
app = FastAPI(
    title="IP2Region Web Service",
    description="IP geolocation query service, supports IPv4 and IPv6",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get(
    "/ip",
    response_model=IPResponse,
    responses={
        401: {"model": ErrorResponse, "description": "Invalid token"},
        400: {
            "model": ErrorResponse,
            "description": "Invalid IP address or query failed",
        },
    },
    summary="Query IP geolocation",
    description="Query geolocation info by IP address, supports IPv4 and IPv6",
)
async def query_ip(
    ip: str = Query(..., description="IP address to query"),
    _: str = Depends(verify_token),
) -> IPResponse:
    """Query IP address geolocation"""
    if ip_service is None:
        logger.error("IP query service not initialized")
        raise HTTPException(status_code=500, detail="Service not initialized")

    result = ip_service.search(ip)

    if result is None:
        logger.warning(f"IP query failed: {ip}")
        raise HTTPException(
            status_code=400, detail=f"Invalid IP address or query failed: {ip}"
        )

    return IPResponse(ip=ip, region=RegionInfo(**result))


@app.post(
    "/ip/batch",
    response_model=BatchIPResponse,
    responses={
        401: {"model": ErrorResponse, "description": "Invalid token"},
    },
    summary="Batch query IP geolocation",
    description="Batch query geolocation info for multiple IP addresses, supports IPv4 and IPv6, max 100 per request",
)
async def query_ip_batch(
    request: BatchIPRequest,
    _: str = Depends(verify_token),
) -> BatchIPResponse:
    """Batch query IP address geolocation"""
    if ip_service is None:
        logger.error("IP query service not initialized")
        raise HTTPException(status_code=500, detail="Service not initialized")

    results: list[BatchIPResultItem] = []
    success_count = 0
    failed_count = 0

    for ip in request.ips:
        result = ip_service.search(ip)
        if result is not None:
            results.append(
                BatchIPResultItem(
                    ip=ip,
                    region=RegionInfo(**result),
                    success=True,
                    error=None,
                )
            )
            success_count += 1
        else:
            results.append(
                BatchIPResultItem(
                    ip=ip,
                    region=None,
                    success=False,
                    error="Invalid IP address or query failed",
                )
            )
            failed_count += 1

    logger.info(
        f"Batch query completed: total={len(request.ips)}, success={success_count}, failed={failed_count}"
    )

    return BatchIPResponse(
        total=len(request.ips),
        success_count=success_count,
        failed_count=failed_count,
        results=results,
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=PORT, reload=APP_ENV == "development")

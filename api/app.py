from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, EmailStr, Field

from agent import route_message


class RouteRequest(BaseModel):
    email: EmailStr = Field(examples=["jan.nowak@example.com"])
    message: str = Field(min_length=1, examples=["Nie działa mi komputer"])

    model_config = {
        "json_schema_extra": {
            "examples": [
                {"email": "jan.nowak@example.com", "message": "Nie działa mi komputer"}
            ]
        }
    }


class RouteResponse(BaseModel):
    recipient: str = Field(examples=["help-desk@example.com"])


app = FastAPI(
    title="AI Mail Router",
    version="1.0.0",
    docs_url="/api/v1/docs",
    redoc_url=None,
)


@app.post("/api/v1/route", response_model=RouteResponse)
async def route(payload: RouteRequest) -> RouteResponse:
    recipient = await route_message(payload.email, payload.message)
    if recipient is None:
        raise HTTPException(status_code=502, detail="Agent nie wywołał narzędzia send_email.")
    return RouteResponse(recipient=recipient)

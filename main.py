from dotenv import load_dotenv
load_dotenv()  # must be first line before any other imports

from fastapi import FastAPI
from api.routes import router

app = FastAPI(
    title="ShipRate Intelligence",
    description="AI triage layer for ShipRate API",
    version="0.1.0"
)

app.include_router(router)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
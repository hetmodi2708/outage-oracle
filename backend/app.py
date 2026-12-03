from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import logging
from pydantic import BaseModel
from agent.agent import run_agent   # tool-calling agent; returns the same shape as retrieval.generate.generate()

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI()

@app.get("/health")
def health():
    return {"status": "ok"}

class SearchRequest(BaseModel):
    query: str

origins = [
    'https://www.outage-oracle.com',
    'https://outage-oracle.com',
    'http://localhost:5173'
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.post('/search')
def search(req: SearchRequest):
    if not req.query.strip():
        raise HTTPException(status_code=400, detail="Empty Query submitted")

    if len(req.query) > 500:
        raise HTTPException(status_code=413, detail="Too large Query submitted")

    try:
        result = run_agent(req.query)
    except Exception as e:
        logger.error(f"Agent failed for query={req.query!r}: {e}")
        raise HTTPException(status_code=500, detail="Search failed")

    logger.info(f"query={req.query!r} confidence={result['confidence']:.2f} incidents={len(result['incidents'])}")
    return result
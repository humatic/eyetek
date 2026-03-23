import logging
from fastapi import FastAPI


logger = logging.getLogger(__name__)


app = FastAPI()


@app.get('/list_cameras')
def list_cameras():
    """GET endpoint to list available cameras"""
    return {
        "status": "success",
        "cameras": [
            {"id": 1, "name": "Front Camera", "status": "online"},
            {"id": 2, "name": "Back Camera", "status": "online"},
            {"id": 3, "name": "Side Camera", "status": "offline"}
        ]
    }

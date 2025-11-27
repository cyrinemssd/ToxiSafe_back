from fastapi import FastAPI, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import sys
import os

# Ajouter le chemin du dossier parent pour accéder à "safety"
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from safety.nlp import ask_model
from safety.detector import detect_pictogram

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # ou précise ton frontend
    allow_methods=["*"],
    allow_headers=["*"],
)

class QuestionInput(BaseModel):
    pictogram: str
    question: str

@app.post("/chatbot/")
def chatbot_answer(data: QuestionInput):
    try:
        raw = ask_model(data.pictogram, data.question)
        return {"answer": raw}
    except Exception as e:
        return {"error": str(e)}

@app.post("/scan/")
def scan_pictogram(file: UploadFile = File(...)):
    try:
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            tmp.write(file.file.read())
            path = tmp.name
        picto = detect_pictogram(path)
        return {"name": picto["name"], "confidence": picto["confidence"]}
    except Exception as e:
        return {"error": str(e)}

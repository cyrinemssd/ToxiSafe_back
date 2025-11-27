from fastapi_app.celery_config import celery_app

from .nlp import generate_answer_from_model, detect_pictogram_from_base64
from .utils import format_risques_conseils, parse_and_format, remove_hazard_codes

@celery_app.task
def answer_question_task(pictogram: str, question: str) -> str:
    raw = generate_answer_from_model(pictogram, question)
    raw = remove_hazard_codes(raw)
    
    if "risque" in question.lower() and "conseil" in raw.lower():
        return format_risques_conseils(raw)
    return parse_and_format(raw)

@celery_app.task
def scan_and_respond_task(base64_image: str) -> dict:
    pictogram = detect_pictogram_from_base64(base64_image)
    if not pictogram:
        raise ValueError("Aucun pictogramme détecté")

    raw = generate_answer_from_model(pictogram["name"], "Quels sont les risques et conseils ?")
    formatted = format_risques_conseils(raw)
    return {
        "pictogramme": pictogram["name"],
        "confiance": pictogram["confidence"],
        "risques_et_conseils": formatted
    }

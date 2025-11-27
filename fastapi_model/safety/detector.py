# safety/detector.py

import os
from ultralytics import YOLO

# BASE_DIR détermine ici le dossier contenant detector.py (i.e. myproject/safety)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# MODEL_PATH pointe maintenant sur safety/best.pt
MODEL_PATH = os.path.join(BASE_DIR, 'best (4).pt')

_model = None

def get_model():
    global _model
    if _model is None:
        if not os.path.isfile(MODEL_PATH):
            raise FileNotFoundError(f"Modèle YOLO non trouvé : {MODEL_PATH}")
        _model = YOLO(MODEL_PATH)
    return _model

def detect_pictogram(image):
    """
    Détecte un ou plusieurs pictogrammes sur une image (PIL ou chemin).
    Retourne une liste de dictionnaires : [{'name': 'GHS02', 'confidence': 0.92}, ...]
    """
    model = get_model()
    results = model(image)
    pictos = []

    for r in results:
        if r.boxes:
            for box in r.boxes:
                cls_id = int(box.cls[0])
                conf = float(box.conf[0])
                label = model.names[cls_id]
                pictos.append({'name': label, 'confidence': conf})

    return pictos if pictos else None

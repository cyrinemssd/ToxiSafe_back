import json
from sqlalchemy.orm import Session
from fastapi_model.db import SessionLocal, engine, Base
from fastapi_model.model import ProduitChimique

# Créer les tables si elles n'existent pas
Base.metadata.create_all(bind=engine)

# Charger JSON
with open("data/produits.json", "r", encoding="utf-8") as f:
    produits = json.load(f)

# Session
db: Session = SessionLocal()

for p in produits:
    produit = ProduitChimique(
        nom=p["nom"],
        reference=p.get("reference"),
        pictogrammes=p.get("pictogrammes")
    )
    db.add(produit)

db.commit()
db.close()

print("✅ Produits chimiques ajoutés avec succès !")

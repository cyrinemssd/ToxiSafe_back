import os
from pathlib import Path
import re
import unicodedata

from transformers import T5ForConditionalGeneration, T5Tokenizer, pipeline

MODEL_DIR = Path("C:/Users/dell/myproject/finetuned_model/finetuned_model")

_tokenizer = None
_model = None
_pipe = None

def _init_pipeline():
    global _tokenizer, _model, _pipe
    if _pipe is None:
        _tokenizer = T5Tokenizer.from_pretrained(str(MODEL_DIR), local_files_only=True)
        _model = T5ForConditionalGeneration.from_pretrained(str(MODEL_DIR), local_files_only=True)
        device = 0 if os.getenv("CUDA_VISIBLE_DEVICES") else -1
        _pipe = pipeline(
            "text2text-generation",
            model=_model,
            tokenizer=_tokenizer,
            device=device
        )

def _format_risques_conseils(text: str, header: str = "Risque") -> str:
    parts = re.split(r"\bConseils?:", text, flags=re.IGNORECASE)
    raw_risques = re.sub(r'(?mi)^(?:#+\s*)?(?:Risque|Danger)?:?', "", parts[0]).strip()
    raw_conseils = ""
    if len(parts) > 1:
        raw_conseils = re.sub(r'(?mi)^(?:#+\s*)?Conseils?:?', "", parts[1]).strip()

    def extract(s: str):
        return [p.strip().rstrip(".;") for p in re.split(r'(?<=[.!?;])\s+', s) if p.strip()]

    def dedupe(phs):
        arr = []
        for phr in phs:
            if re.match(r'^[-–]+$', phr): continue
            norm = unicodedata.normalize("NFKD", phr)
            norm = re.sub(r"[^\w\s]", "", norm).lower()
            toks = set(t.rstrip("s") if len(t) > 3 else t for t in norm.split())
            if len(toks) > 1: arr.append((phr, toks))
        arr.sort(key=lambda x: len(x[1]), reverse=True)
        uniq, seen = [], []
        for phr, toks in arr:
            if any(toks.issubset(s) for s in seen): continue
            uniq.append(phr)
            seen.append(toks)
        return uniq

    risques = dedupe(extract(raw_risques))
    conseils = dedupe(extract(raw_conseils))
    sections = []
    if risques:
        sections.append(header + "")  # Sans le "s:" gênant
        sections += [f"- {r}" for r in risques]
    if conseils:
        if sections: sections.append("")
        sections.append("Conseils:")
        sections += [f"- {c}" for c in conseils]
    return "\n".join(sections) or "Pas de risques ni de conseils détectés."

def ask_model(pictogram: str, question: str, language: str = "Français") -> str:
    _init_pipeline()
    if language.lower() == "english":
        prompt = f"Pictogram {pictogram}. Question: {question}"
    else:
        prompt = f"Pictogramme {pictogram}. Question : {question}"
    out = _pipe(prompt, max_length=200, num_beams=5, early_stopping=True)
    raw = out[0].get("generated_text", "").strip()
    if re.search(r"\b(?:risque|danger)s?\b", question, re.IGNORECASE) and re.search(r"\bConseils?:", raw, re.IGNORECASE):
        header = "Dangers" if re.search(r"\bdangers?\b", question, re.IGNORECASE) else "Risques"
        return _format_risques_conseils(raw, header[:-1])
    return raw
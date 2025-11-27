import re
import unicodedata

def remove_hazard_codes(text: str) -> str:
    return re.sub(r"H\d{3}", "", text)

def parse_and_format(text: str) -> str:
    text = remove_hazard_codes(text)
    text = text.replace("/", " ")
    text = text.strip().replace("\n", " ")
    text = re.sub(r" {2,}", " ", text)
    text = re.sub(r"[\-–•]\s*\*?", ". ", text)

    sentences = re.split(r'(?<=[.!?;])\s+', text)
    def normalize(s: str) -> str:
        s = s.replace("/", " ")
        norm = unicodedata.normalize('NFKD', s)
        norm = re.sub(r"[^\w\s]", "", norm)
        norm = re.sub(r"\s+", " ", norm).lower().strip()
        tokens = norm.split()
        tokens = [tok.rstrip('s') if len(tok) > 3 else tok for tok in tokens]
        return " ".join(tokens)

    items = [(sent, set(normalize(sent).split())) for sent in sentences if sent.strip()]
    items.sort(key=lambda x: len(x[1]), reverse=True)

    unique, seen = [], []
    for sent, toks in items:
        if any(toks.issubset(s) for s in seen):
            continue
        unique.append(sent.rstrip('.;'))
        seen.append(toks)
    return ' '.join(unique)

def format_risques_conseils(text: str) -> str:
    text = remove_hazard_codes(text)
    text = text.replace("/", " ")
    parts = re.split(r"\bConseils?:", text, flags=re.IGNORECASE)
    raw_risques = parts[0]
    raw_conseils = parts[1] if len(parts) > 1 else ''

    raw_risques = re.sub(r'(?mi)^(?:#+\s*)?Risque:?', '', raw_risques)
    raw_conseils = re.sub(r'(?mi)^(?:#+\s*)?Conseils?:?', '', raw_conseils)
    raw_risques = re.sub(r'(?m)^[>\-\*\s]+', '', raw_risques).strip()
    raw_conseils = re.sub(r'(?m)^[>\-\*\s]+', '', raw_conseils).strip()

    def split_phrases(s: str) -> list[str]:
        return [p.strip().rstrip('.;') for p in re.split(r'(?<=[.!?;])\s+', s) if p.strip()]

    def dedupe(phrases: list[str]) -> list[str]:
        items = []
        for phr in phrases:
            if re.match(r'^[-–]+$', phr):
                continue
            norm = unicodedata.normalize('NFKD', phr)
            norm = re.sub(r"[^\w\s]", "", norm).lower().strip()
            tokens = norm.split()
            tokens = [t.rstrip('s') if len(t)>3 else t for t in tokens]
            toks_set = set(tokens)
            if len(toks_set) <= 1:
                continue
            items.append((phr, toks_set))
        items.sort(key=lambda x: len(x[1]), reverse=True)
        unique, seen = [], []
        for phr, toks in items:
            if any(toks.issubset(s) for s in seen):
                continue
            unique.append(phr)
            seen.append(toks)
        return unique

    risques = dedupe(split_phrases(raw_risques))
    conseils = dedupe(split_phrases(raw_conseils))

    output = []
    if risques:
        output.append("Risque:")
        output.extend(f"- {r}" for r in risques)
    if conseils:
        output.append("\nConseils:")
        output.extend(f"- {c}" for c in conseils)

    return '\n'.join(output) if output else "Pas de risques ni de conseils détectés."

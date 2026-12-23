#!/usr/bin/env python3
"""
intent_core.py — Intent Core: de una descripción en texto libre a parámetros
musicales neutros, compartido por las herramientas de la suite
(versión 1.0).

────────────────────────────────────────────────────────────────────────────
Fundamento
────────────────────────────────────────────────────────────────────────────
  Cada herramienta tenía su propio diccionario de palabras clave y, cuando no
  reconocía nada, rellenaba en silencio con Do mayor. Este módulo da UNA sola
  interpretación (español e inglés, expresiones compuestas, negación) y dice
  qué palabras NO ha entendido, para que quien lo use pueda avisar.
  Lo usan: chord_progression_generator.py, theorist.py (motor local) y
  latentscore_composer.py. Solo biblioteca estándar.

────────────────────────────────────────────────────────────────────────────
Modos de uso
────────────────────────────────────────────────────────────────────────────
  python intent_core.py "marcha fúnebre solemne"
  python intent_core.py "a sad lullaby"

  from intent_core import interpret
  it = interpret("fiesta alegre y bailable")
  it["recognized"]   # False si no se entendió nada
  it["mode"], it["tempo"], it["valence"], it["arousal"], it["unknown"]

  Es un vocabulario cerrado, no comprensión del lenguaje: lo que no esté en
  CONCEPTS aparece en `unknown`.
"""
import json
import re
import sys
import unicodedata

# (nombre, prioridad, términos, atributos). Un término acabado en * es una raíz.
# Prioridad: 3 = forma o indicación explícita, 2 = afecto, 1 = ambiente.
CONCEPTS = [
    ("funebre", 3, "marcha funebre|funeral march|funebre|funeral|luto|mourning|requiem|elegia|elegy|duelo",
     dict(mode="minor", tempo=60, valence=-0.8, arousal=-0.5, arc="tragedy", style="romantic")),
    ("nana", 3, "nana|cancion de cuna|lullaby|arrullo|berceuse",
     dict(mode="major", tempo=66, valence=0.3, arousal=-0.8, arc="meditation", style="diatonic",
          complexity=-0.25, tension="neutral")),
    ("fiesta", 3, "fiesta|festivo|festive|bailable|baile|party|dance|danceable|upbeat|celebracion|celebration",
     dict(mode="major", tempo=124, valence=0.8, arousal=0.8, style="pop", arc="hero")),
    ("lento", 3, "lento|lenta|slow|despacio|adagio", dict(tempo=60, arousal=-0.5)),
    ("rapido", 3, "rapido|rapida|fast|veloz|allegro|presto", dict(tempo=140, arousal=0.8)),
    ("triste", 2, "triste|tristeza|sad|sadness|sorrow*|dolor*|llanto|lloroso|grief",
     dict(mode="minor", tempo=72, valence=-0.7, arousal=-0.3, arc="tragedy")),
    ("melancolia", 2, "melancol*|melanchol*|nostalg*|wistful|anoranza|saudade",
     dict(mode="minor", tempo=72, valence=-0.4, arousal=-0.3, style="romantic", arc="romance")),
    ("oscuro", 2, "oscuro|oscura|oscuridad|sombrio|sombria|lugubre|tenebroso|siniestro|dark|darkness|gloomy|ominous",
     dict(mode="minor", valence=-0.6, complexity=0.1)),
    ("alegre", 2, "alegre|alegria|feliz|felicidad|happy|happiness|joy|joyful|cheerful|jubilo",
     dict(mode="major", tempo=120, valence=0.8, arousal=0.4, arc="hero")),
    ("luminoso", 2, "luminoso|luminosa|brillante|bright|radiante",
     dict(mode="major", valence=0.6, style="diatonic")),
    ("esperanza", 2, "esperanza|esperanzador|esperanzadora|hope|hopeful",
     dict(mode="major", valence=0.5, style="romantic", arc="romance")),
    ("calma", 2, "calma|calmado|tranquil*|sereno|serena|serenidad|calm|peaceful|relaj*|relax*|suave|gentle|paz",
     dict(tempo=70, arousal=-0.7, tension="neutral", complexity=-0.15, arc="meditation")),
    ("meditativo", 2, "meditacion|meditativo|meditation|meditative|zen|contemplativ*",
     dict(tempo=56, arousal=-0.8, arc="meditation", tension="neutral")),
    ("energico", 2, "energico|energia|vivo|energetic|lively|frenetico|frantic",
     dict(tempo=136, arousal=0.8)),
    ("tenso", 2, "tenso|tensa|tension|tense|suspense|inquiet*|ansiedad|anxious|anxiety",
     dict(valence=-0.4, arousal=0.5, tension="crescendo", complexity=0.2, arc="mystery")),
    ("urgente", 2, "urgente|urgencia|urgent|urgency|persecucion|chase",
     dict(tempo=132, arousal=0.8, tension="late_climax", complexity=0.15)),
    ("batalla", 2, "epico|epica|epic|batalla|battle|guerra|war|grandioso",
     dict(mode="minor", tempo=100, arousal=0.8, style="romantic", arc="hero", complexity=0.15)),
    ("heroico", 2, "heroico|heroica|heroic|triunf*|triumph*|victoria|victory",
     dict(mode="major", tempo=108, valence=0.6, arousal=0.7, style="romantic", arc="hero")),
    ("agresivo", 2, "agresivo|agresiva|aggressive|furioso|furia|angry|anger|rabia",
     dict(mode="minor", tempo=140, valence=-0.6, arousal=0.9, complexity=0.2)),
    ("solemne", 2, "solemne|solemn|majestuoso|majestic|ceremonial",
     dict(tempo=66, arousal=-0.2, complexity=0.05)),
    ("misterio", 2, "misterio|misterioso|misteriosa|myster*|enigmatico",
     dict(mode="dorian", style="modal", arc="mystery", tension="wave", complexity=0.2)),
    ("ambiguo", 2, "ambiguo|ambigua|ambiguous", dict(mode="dorian", style="modal", arc="mystery")),
    ("amor", 2, "amor|love|romantico|romantica|romantic|tierno|tierna|tender",
     dict(mode="major", tempo=76, valence=0.4, style="romantic", arc="romance")),
    ("intimo", 2, "intimo|intima|intimate", dict(arousal=-0.4, complexity=-0.2, style="diatonic")),
    ("lluvia", 1, "lluvia|lluvioso|llover|rain|rainy|drizzle",
     dict(mode="minor", tempo=70, valence=-0.2, arousal=-0.5, scene="lluvia")),
    ("noche", 1, "noche|nocturno|night|nocturne|midnight|medianoche", dict(arousal=-0.5, scene="noche")),
    ("tormenta", 1, "tormenta|tempestad|storm|thunder|trueno",
     dict(mode="minor", tempo=132, valence=-0.4, arousal=0.8, scene="tormenta")),
    ("amanecer", 1, "amanecer|alba|dawn|sunrise",
     dict(mode="major", valence=0.4, arousal=-0.3, scene="amanecer")),
    # estilos explícitos
    ("jazz", 3, "jazz|jazzistico|bebop", dict(style="jazz", complexity=0.3, scene="jazz")),
    ("blues", 3, "blues", dict(style="blues")),
    ("folk", 3, "folk|folclor*", dict(style="folk")),
    ("barroco", 3, "barroco|baroque|clasico|clasica|classical", dict(style="baroque")),
    ("impresionista", 3, "impresionista|impressionist*", dict(style="impressionist")),
    ("modal", 3, "modal", dict(style="modal")),
    ("pop", 3, "pop", dict(style="pop", complexity=-0.2)),
    ("flamenco", 3, "flamenco|espanol|espanola|spanish", dict(mode="phrygian_dominant", style="flamenco")),
    ("oriental", 3, "oriental", dict(mode="phrygian_dominant", style="flamenco")),
    ("ambient", 3, "ambient|ambiental|drone", dict(arousal=-0.6, scene="ambient", tension="neutral")),
    # modos explícitos
    ("m_menor", 4, "en menor|modo menor|minor", dict(mode="minor")),
    ("m_mayor", 4, "en mayor|modo mayor|major", dict(mode="major")),
    ("m_dorico", 4, "dorico|dorian", dict(mode="dorian")),
    ("m_frigio", 4, "frigio|phrygian", dict(mode="phrygian")),
    ("m_lidio", 4, "lidio|lydian", dict(mode="lydian")),
    ("m_mixolidio", 4, "mixolidio|mixolydian", dict(mode="mixolydian")),
    # complejidad y forma de la tensión
    ("simple", 3, "simple|sencillo|sencilla", dict(complexity=-0.3)),
    ("complejo", 3, "complejo|compleja|complex|elaborado|sofisticado", dict(complexity=0.3)),
    ("ascendente", 3, "ascendente|crescendo|creciente|rising", dict(tension="crescendo")),
    ("descendente", 3, "descendente|decrescendo|menguante|falling", dict(tension="decrescendo")),
    ("climax", 3, "climax", dict(tension="late_climax")),
    ("circular", 3, "circular|ciclico", dict(tension="wave")),
]

_NEG = {"no", "sin", "ni", "nunca", "not", "without", "never", "nada", "menos", "less"}

_STOP = set("""a al algo como con de del el en es la las lo los muy mas un una unos unas para por que se
su y o e u pero cuando donde mientras tipo estilo musica music pieza piece cancion song tema obra
sonido suene sonar quiero hazlo haz mas poco bastante the an and or of in on to for with at like very
more bit some something sounds sound make it is be this that from
no sin ni nunca not without never nada menos less compases bars""".split())


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def _regex(term: str) -> str:
    stem = term.endswith("*")
    body = re.escape(term.rstrip("*")).replace(r"\ ", r"\s+")
    tail = r"[a-z]*" if stem else r"(?:s|es)?"
    return r"(?<![a-z0-9])" + body + tail + r"(?![a-z0-9])"


def interpret(text: str) -> dict:
    """Devuelve un dict con: recognized, concepts, negated, unknown y los
    atributos deducidos (None/0.0 cuando el texto no dice nada de ellos):
    mode, tempo, style, arc, tension, scene, valence, arousal, complexity."""
    norm = normalize(text or "")
    cands = []
    for name, prio, terms, attrs in CONCEPTS:
        for term in terms.split("|"):
            for m in re.finditer(_regex(term), norm):
                cands.append((m.end() - m.start(), prio, m.start(), m.end(), name, attrs))
    cands.sort(key=lambda c: (-c[0], -c[1], c[2]))
    taken, hits, negated = [], [], []
    for _, prio, s, e, name, attrs in cands:
        if any(s < te and e > ts for ts, te in taken):
            continue
        taken.append((s, e))
        clause = re.split(r"[,.;:!?]|\bpero\b|\bbut\b", norm[:s])[-1]     # la negación no cruza comas
        if set(re.findall(r"[a-z]+", clause)[-2:]) & _NEG:
            negated.append(name)
        elif name not in [h[2] for h in hits]:
            hits.append((prio, s, name, attrs))
    hits.sort(key=lambda h: (-h[0], h[1]))          # prioridad y orden de aparición

    out = dict(recognized=bool(hits), concepts=[h[2] for h in hits], negated=negated,
               mode=None, tempo=None, style=None, arc=None, tension=None, scene=None,
               valence=0.0, arousal=0.0, complexity=0.0)
    for key in ("mode", "tempo", "style", "arc", "tension", "scene"):
        out[key] = next((h[3][key] for h in hits if key in h[3]), None)
    # En el modo, el afecto pesa más que la forma: "nana triste" es menor.
    by_mood = sorted(hits, key=lambda h: {4: 0, 2: 1, 3: 2, 1: 3}[h[0]])
    out["mode"] = next((h[3]["mode"] for h in by_mood if "mode" in h[3]), None)
    for key in ("valence", "arousal"):
        vals = [h[3][key] for h in hits if key in h[3]]
        out[key] = sum(vals) / len(vals) if vals else 0.0
    out["complexity"] = sum(h[3].get("complexity", 0.0) for h in hits)

    rest = list(norm)
    for s, e in taken:
        rest[s:e] = " " * (e - s)
    out["unknown"] = [w for w in re.findall(r"[a-z]{3,}", "".join(rest)) if w not in _STOP]
    return out


def warning_for(it: dict) -> str | None:
    """Texto de aviso para mostrar por stderr, o None si todo se entendió."""
    if not it["recognized"]:
        return ("[AVISO] No he entendido la descripción: se usan los valores por defecto. "
                "Usa --key/--tempo o términos como: fúnebre, nana, triste, alegre, calma, épico.")
    if it["unknown"]:
        return "[AVISO] Palabras no interpretadas: " + ", ".join(it["unknown"])
    return None


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        sys.exit(0)
    print(json.dumps(interpret(" ".join(sys.argv[1:])), ensure_ascii=False, indent=2))

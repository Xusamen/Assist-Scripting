"""
ai_engine.py  —  VERSION GEMINI (google-genai SDK)
----------------------------------------------------
Moteur IA pour le mapping texte libre / Gherkin -> Keywords Robot Framework.
Utilise le SDK officiel Google Gemini.

Variable d'environnement requise : GEMINI_API_KEY
Obtenir une cle gratuite : https://aistudio.google.com/app/apikey
"""

import os
import re
import json
import logging
from typing import Dict, List, Optional, Tuple

from google import genai

logger = logging.getLogger(__name__)

GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "models/gemini-2.5-flash")
AI_LABEL     = f"Google Gemini ({GEMINI_MODEL})"


# ══════════════════════════════════════════════════════════════════════════════
#  CLIENT GEMINI
# ══════════════════════════════════════════════════════════════════════════════

def _get_client() -> Optional[genai.Client]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    return genai.Client(api_key=api_key)


def check_ai_available() -> Tuple[bool, str]:
    """Verifie que la cle Gemini est presente."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return False, "❌ Variable **GEMINI_API_KEY** manquante."
    return True, f"✅ Gemini configuré ({GEMINI_MODEL})"


# ══════════════════════════════════════════════════════════════════════════════
#  PROMPT SYSTEME
# ══════════════════════════════════════════════════════════════════════════════

def build_system_prompt(keywords_by_module: Dict[str, List]) -> str:
    """
    Prompt structure pour Gemini.
    Catalogue complet + regles claires + schema JSON strict.
    """
    catalogue_lines = []
    for module, keywords in keywords_by_module.items():
        catalogue_lines.append(f"\n### Module : {module}")
        for kw in keywords:
            if isinstance(kw, dict):
                name = kw.get("name", "")
                args = kw.get("args", [])
                if args:
                    catalogue_lines.append(f"  - {name}  [args: {', '.join(args)}]")
                else:
                    catalogue_lines.append(f"  - {name}")
            else:
                catalogue_lines.append(f"  - {kw}")

    catalogue_str = "\n".join(catalogue_lines)

    return f"""Tu es un expert en automatisation de tests Robot Framework.
Convertis chaque etape du cas de test en keyword EXACT du catalogue ci-dessous.

## CATALOGUE DES KEYWORDS DISPONIBLES
{catalogue_str}

## REGLES STRICTES

### R1 — Keyword avec valeurs concretes interpolees
Le champ 'keyword' doit contenir les VALEURS REELLES substituees a la place des variables.

Catalogue : je saisis "${{texte}}" sur l'image "${{nom_image}}"  [args: ${{texte}}, ${{nom_image}}]
Texte     : je saisis admin sur champ_user
CORRECT   : keyword = je saisis "admin" sur l'image "champ_user"
INCORRECT : keyword = je saisis "${{texte}}" sur l'image "${{nom_image}}"

Catalogue : je clique sur le bouton "${{nom_bouton}}"  [args: ${{nom_bouton}}]
Texte     : je clique sur bouton_valider
CORRECT   : keyword = je clique sur le bouton "bouton_valider"

Catalogue : l'image "${{nom_icone}}" doit etre visible  [args: ${{nom_icone}}]
Texte     : l'icone icone_accueil doit etre visible
CORRECT   : keyword = l'image "icone_accueil" doit etre visible

REGLE : substitue chaque ${{variable}} par la valeur concrete. Le champ args doit etre [].

### R2 — Extraction des valeurs
Identifie les valeurs dans le texte et substitue-les dans le keyword a la place des ${{variable}}.
Respecte l'ordre des [args:] pour savoir quelle valeur remplace quelle variable.

### R3 — Prefixes Gherkin a ignorer
FR : Etant donne que / Etant donne / Quand / Lorsque / Alors / Et / Mais / Sachant que
EN : Given / When / Then / And / But

### R4 — Numerotation SquashTM a ignorer
Ignore les numeros en debut de ligne : 1. 2. 3.

### R5 — Pas de correspondance
Si aucun keyword ne correspond -> matched: false, suggestion = keyword le plus proche.

### R6 — Confiance
HIGH = correspondance evidente | MEDIUM = probable | LOW = vague

## FORMAT DE SORTIE
Reponds UNIQUEMENT en JSON valide, sans balises markdown.

{{
  "test_name": "Nom du cas de test",
  "modules_used": ["module1"],
  "steps": [
    {{
      "original":   "texte original",
      "keyword":    "Nom Exact Du Keyword",
      "args":       ["valeur1", "valeur2"],
      "module":     "nom_du_module",
      "confidence": "HIGH",
      "matched":    true
    }},
    {{
      "original":   "etape sans correspondance",
      "keyword":    null,
      "args":       [],
      "module":     null,
      "confidence": null,
      "matched":    false,
      "suggestion": "keyword le plus proche ou null"
    }}
  ],
  "has_unmatched": false,
  "warnings": []
}}"""


# ══════════════════════════════════════════════════════════════════════════════
#  MAPPING PRINCIPAL
# ══════════════════════════════════════════════════════════════════════════════

def map_steps_to_keywords(
    user_text: str,
    keywords_by_module: Dict[str, List],
    model: str = None
) -> Tuple[Optional[Dict], str]:
    """Mappe le texte utilisateur sur les keywords via Gemini SDK."""
    ok, msg = check_ai_available()
    if not ok:
        return None, msg

    if not keywords_by_module:
        return None, "❌ Aucun keyword disponible — verifiez le depot Git."

    client       = _get_client()
    active_model = model or GEMINI_MODEL
    system_prompt = build_system_prompt(keywords_by_module)

    full_prompt = (
        system_prompt
        + "\n\nVoici le cas de test a convertir :\n\n---\n"
        + user_text.strip()
        + "\n---\n\nReponds UNIQUEMENT en JSON valide, sans markdown."
    )

    # Liste des modeles a essayer dans l ordre (fallback automatique)
    models_to_try = [active_model]
    if active_model == "models/gemini-2.5-flash" and "models/gemini-3.1-flash-lite" not in models_to_try:
        models_to_try.append("models/gemini-3.1-flash-lite")
    if active_model == "models/gemini-3.1-flash-lite" and "models/gemini-2.5-flash" not in models_to_try:
        models_to_try.insert(0, "models/gemini-2.5-flash")

    last_error = ""
    for attempt_model in models_to_try:
        # 3 tentatives par modele avec attente exponentielle
        for attempt in range(1, 4):
            try:
                logger.info(f"Appel Gemini SDK ({attempt_model}) — tentative {attempt}/3...")
                response = client.models.generate_content(
                    model=attempt_model,
                    contents=full_prompt,
                )

                raw = response.text
                if not raw:
                    last_error = "Gemini a retourne une reponse vide."
                    continue

                clean = re.sub(r"```json|```", "", raw).strip()
                result = json.loads(clean)
                if attempt_model != active_model:
                    logger.info(f"Succes avec le modele de fallback : {attempt_model}")
                return result, ""

            except json.JSONDecodeError as e:
                logger.error(f"JSON invalide : {e}")
                last_error = f"JSON invalide : {e}"
                break  # JSON invalide = pas la peine de reessayer ce modele

            except Exception as e:
                err_str = str(e)
                if "503" in err_str or "UNAVAILABLE" in err_str or "429" in err_str:
                    wait = 2 ** attempt  # 2s, 4s, 8s
                    logger.warning(f"Modele {attempt_model} indisponible — attente {wait}s...")
                    import time
                    time.sleep(wait)
                    last_error = err_str
                else:
                    # Erreur non recuperable (auth, quota, etc.)
                    logger.error(f"Erreur Gemini : {e}")
                    return None, f"❌ Erreur Gemini : `{e}`"

    return None, f"❌ Tous les modeles Gemini sont indisponibles. Derniere erreur : `{last_error}`"


# ══════════════════════════════════════════════════════════════════════════════
#  GENERATION DU SCRIPT .ROBOT
# ══════════════════════════════════════════════════════════════════════════════

def _find_setup_keyword(keywords_by_module: Dict) -> str:
    """Detecte automatiquement le keyword d initialisation Sikuli."""
    import unicodedata

    def normalize(s):
        return unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode().lower()

    patterns = [
        r"demarrer.*environnement",
        r"initialiser.*sikuli",
        r"start.*sikuli",
        r"setup.*test",
        r"preparer.*test",
        r"demarrer.*test",
    ]
    for module, keywords in keywords_by_module.items():
        for kw in keywords:
            name = kw.get("name", "") if isinstance(kw, dict) else str(kw)
            name_norm = normalize(name)
            for pattern in patterns:
                if re.search(pattern, name_norm):
                    return name
    return ""


def _gherkin_prefix(index: int, total: int) -> str:
    """
    Retourne le prefixe Gherkin selon la position de l etape.
    index 0           -> Given
    index 1           -> When
    index intermediaire -> And
    dernier index     -> Then (sauf si 1 seule etape)
    """
    if total == 1:
        return "Given"
    if index == 0:
        return "Given"
    if index == total - 1:
        return "Then"
    if index == 1:
        return "When"
    return "And"


def generate_robot_script(
    mapping_result: Dict,
    selected_modules: List[str],
    test_suite_name: str = "Suite Generee",
    with_sikuli_setup: bool = True,
    keywords_by_module: Dict = None,
    documentation: str = "",
) -> str:
    """
    Genere un script .robot au format standardise :

    *** Settings ***
    Resource         ../resources/module.resource
    Library          OperatingSystem

    Suite Setup     Start Sikuli Process
    Suite Teardown  Stop Remote Server

    *** Variables ***
    ${IMAGE_PATH}    ${CURDIR}${/}images

    *** Test Cases ***
    Nom du test
        [Documentation]    Description saisie par l utilisateur
        Given ...
        When ...
        And ...
        Then ...
    """
    lines = []

    # ── *** Settings *** ─────────────────────────────────────────────────────
    lines.append("*** Settings ***")

    for module in selected_modules:
        lines.append(f"Resource         ../resources/{module}.resource")
    
    lines.append("Library          OperatingSystem")
    lines.append("")
    lines.append("Suite Setup     Start Sikuli Process")
    lines.append("Suite Teardown  Stop Remote Server")
    lines.append("")
    
    # ── *** Variables *** ────────────────────────────────────────────────────
    lines.append("*** Variables ***")
    lines.append("${IMAGE_PATH}    ${CURDIR}${/}images")
    lines.append("")

    # ── *** Test Cases *** ───────────────────────────────────────────────────
    lines.append("*** Test Cases ***")
    test_name = re.sub(
        r'[^\w\s\-àâäéèêëîïôùûüç]', '',
        mapping_result.get("test_name", "Cas de test")
    ).strip()
    lines.append(test_name)

    # Documentation saisie par l utilisateur
    doc = documentation.strip() if documentation else "Cas de test genere via Robot Bridge"
    lines.append(f"    [Documentation]    {doc}")
    lines.append("")

    # Recupere uniquement les etapes mappees pour le prefixage Gherkin
    matched_steps = [s for s in mapping_result.get("steps", []) if s.get("matched", False)]
    unmatched_steps = [s for s in mapping_result.get("steps", []) if not s.get("matched", False)]
    total_matched = len(matched_steps)

    # Affiche les etapes non mappees en commentaire en premier
    for step in unmatched_steps:
        lines.append(f"    # ⚠️ NON MAPPE: {step.get('original', '')}")
        if step.get("suggestion"):
            lines.append(f"    # 💡 Suggestion: {step['suggestion']}")

    # Genere les etapes mappees avec prefixe Gherkin
    for idx, step in enumerate(matched_steps):
        keyword    = step.get("keyword", "")
        confidence = step.get("confidence", "HIGH")
        prefix     = _gherkin_prefix(idx, total_matched)

        step_line = f"    {prefix} {keyword}"

        if confidence == "LOW":
            step_line += "    # ⚠️ confiance faible"
        elif confidence == "MEDIUM":
            step_line += "    # ℹ️ a verifier"

        lines.append(step_line)

    lines.append("")
    for w in mapping_result.get("warnings", []):
        lines.append(f"# ⚠️ {w}")

    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
#  ANALYSE DE QUALITE
# ══════════════════════════════════════════════════════════════════════════════

def analyze_mapping_quality(mapping_result: Dict) -> Dict:
    steps = mapping_result.get("steps", [])
    total = len(steps)
    if total == 0:
        return {
            "total": 0, "matched": 0, "unmatched": 0,
            "quality_score": 0, "unmatched_steps": [],
        }

    matched   = [s for s in steps if s.get("matched")]
    unmatched = [s for s in steps if not s.get("matched")]
    high      = [s for s in matched if s.get("confidence") == "HIGH"]
    medium    = [s for s in matched if s.get("confidence") == "MEDIUM"]
    low       = [s for s in matched if s.get("confidence") == "LOW"]

    score = (len(high) * 1.0 + len(medium) * 0.7 + len(low) * 0.4) / total * 100

    return {
        "total":           total,
        "matched":         len(matched),
        "unmatched":       len(unmatched),
        "high":            len(high),
        "medium":          len(medium),
        "low":             len(low),
        "quality_score":   round(score, 1),
        "unmatched_steps": [s.get("original") for s in unmatched],
    }

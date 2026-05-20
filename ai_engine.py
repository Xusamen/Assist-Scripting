"""
ai_engine.py  —  VERSION GEMINI (google-genai SDK)
----------------------------------------------------
Moteur IA pour le mapping texte libre / Gherkin → Keywords Robot Framework.

Architecture :
  - Aucun catalogue statique hardcodé.
  - load_project_resources(project) parse les .resource depuis le dépôt Git cloné
    et fusionne avec les métadonnées locales ./meta/{stem}.meta.json
  - KNOWN_CATALOGUES est rempli dynamiquement à chaque chargement de projet.
  - Supporte la combinaison de plusieurs .resource pour la génération.

Variable d'environnement requise : GEMINI_API_KEY
"""

import json
import logging
import os
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from google import genai

# Import git_logic pour réutiliser parse_keywords_from_resource et les constantes
from git_logic import (
    LOCAL_REPO_PATH,
    RESOURCES_DIR,
    parse_keywords_from_resource,
)

logger = logging.getLogger(__name__)

GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "models/gemini-2.5-flash")
AI_LABEL     = f"Google Gemini ({GEMINI_MODEL})"

# Dossier local des métadonnées (non versionné dans Git)
META_DIR = Path("./meta")

# Registre dynamique des catalogues enrichis
# Clé : "{projet}/{stem}"  ex: "PGETAB/pgetab-keywords"
# Valeur : dict catalogue avec keywords enrichis
def _get_catalogues() -> Dict[str, dict]:
    import streamlit as st
    if "ai_known_catalogues" not in st.session_state:
        st.session_state.ai_known_catalogues = {}
    return st.session_state.ai_known_catalogues


# ══════════════════════════════════════════════════════════════════════════════
#  KEYWORDS TECHNIQUES À EXCLURE DU PROMPT
#  Ce sont les implémentations internes, invisibles pour l'utilisateur.
# ══════════════════════════════════════════════════════════════════════════════

def _is_functional(kw_name: str) -> bool:
    # Préfixe underscore = interne
    if kw_name.startswith("_"):
        return False
    # snake_case avec underscore ET tout en minuscules = technique
    # ex: lancer_app, saisir_donnee, cliquer_bouton
    # Mais PAS : pause, clique, saisis, verification (mots simples sans underscore)
    if "_" in kw_name and re.match(r'^[a-z][a-z0-9_]*$', kw_name):
        return False
    return True


# ══════════════════════════════════════════════════════════════════════════════
#  CHARGEMENT DES MÉTADONNÉES LOCALES
# ══════════════════════════════════════════════════════════════════════════════

def _load_meta(stem: str) -> dict:
    """
    Charge ./meta/{stem}.meta.json.
    Retourne {} si le fichier n'existe pas ou est invalide.
    Le keyword passe quand même, juste sans enrichissement.
    """
    meta_path = META_DIR / f"{stem}.meta.json"
    if not meta_path.exists():
        logger.info(f"Pas de meta.json pour '{stem}' — keywords bruts utilisés.")
        return {}
    try:
        return json.loads(meta_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        logger.warning(f"meta.json invalide pour '{stem}' : {e} — ignoré.")
        return {}


# ══════════════════════════════════════════════════════════════════════════════
#  FUSION PARSEUR + MÉTADONNÉES
# ══════════════════════════════════════════════════════════════════════════════

def _merge_keyword(parsed_kw: dict, meta_keywords: dict) -> dict:
    """
    Fusionne un keyword parsé brut avec ses métadonnées.

    Règle de priorité :
      - args       → toujours du parseur (source de vérité du .resource)
      - doc        → meta.json si présent, sinon vide
      - robot_call → meta.json si présent, sinon reconstruit depuis nom + args
      - example    → meta.json si présent, sinon vide
    """
    name     = parsed_kw.get("name", "")
    args     = parsed_kw.get("args", [])           # Toujours du parseur
    meta_kw  = meta_keywords.get(name, {})

    # Reconstruction basique du robot_call si absent du meta
    if not meta_kw.get("robot_call") and args:
        arg_placeholders = "    ".join(
            a.replace("${", "{").replace("}", "}")
            for a in args
        )
        default_robot_call = f"{name}    {arg_placeholders}"
    elif not meta_kw.get("robot_call"):
        default_robot_call = name
    else:
        default_robot_call = meta_kw["robot_call"]

    return {
        "name":       name,
        "args":       args,
        "doc":        meta_kw.get("doc", ""),
        "robot_call": default_robot_call,
        "example":    meta_kw.get("example", ""),
    }


# ══════════════════════════════════════════════════════════════════════════════
#  CHARGEMENT DYNAMIQUE DES RESSOURCES DU PROJET
# ══════════════════════════════════════════════════════════════════════════════

def load_project_resources(project: str = None) -> List[str]:
    """
    Parse tous les .resource du projet depuis le dépôt Git cloné,
    fusionne avec les métadonnées locales ./meta/ et enregistre
    dans KNOWN_CATALOGUES.

    Appelé par app.py après clone_or_pull_repo() et après changement de projet.

    Paramètres
    ----------
    project : nom du projet (ex: "PGETAB") ou None / "." pour la racine

    Retourne
    --------
    Liste des clés de catalogues chargés (ex: ["PGETAB/pgetab-keywords"])
    """
    loaded_keys = []

    # Déterminer le dossier resources/ à scanner
    if project and project not in (None, "."):
        resources_path = LOCAL_REPO_PATH / project / RESOURCES_DIR
        key_prefix     = f"{project}/"
    else:
        resources_path = LOCAL_REPO_PATH / RESOURCES_DIR
        key_prefix     = ""

    if not resources_path.exists():
        logger.warning(f"load_project_resources : {resources_path} introuvable.")
        return []

    for resource_file in sorted(resources_path.glob("*.resource")):
        rel           = resource_file.relative_to(resources_path).with_suffix("")
        stem        = resource_file.stem          # ex: "pgetab-keywords"
        catalogue_key = f"{key_prefix}{rel}"     # ex: "PGETAB/pgetab-keywords"

        # 1. Parser les keywords depuis le .resource (via git_logic)
        parsed_keywords = parse_keywords_from_resource(resource_file)

        # 2. Filtrer : garder uniquement les keywords fonctionnels
        functional = [k for k in parsed_keywords if _is_functional(k["name"])]

        if not functional:
            logger.info(f"  {catalogue_key} : aucun keyword fonctionnel trouvé.")
            continue

        # 3. Charger les métadonnées locales
        meta = _load_meta(stem)
        meta_keywords = meta.get("keywords", {})
        meta_rules    = meta.get("rules", [])
        meta_desc     = meta.get("description", f"Keywords issus de {resource_file.name}")

        # 4. Fusionner chaque keyword
        enriched_keywords = [
            _merge_keyword(kw, meta_keywords)
            for kw in functional
        ]

        # 5. Construire le chemin Resource relatif pour le bloc *** Settings ***
        resource_path_rel = f"../resources/{rel}.resource"

        # 6. Enregistrer dans KNOWN_CATALOGUES
        _get_catalogues()[catalogue_key] = {
            "name":          catalogue_key,
            "stem":          stem,
            "resource_path": resource_path_rel,
            "description":   meta_desc,
            "keywords":      enriched_keywords,
            "rules":         meta_rules,
        }

        loaded_keys.append(catalogue_key)
        logger.info(
            f"  Catalogue chargé : {catalogue_key} "
            f"({len(enriched_keywords)} keywords fonctionnels)"
        )

    return loaded_keys


def list_known_resources() -> List[str]:
    """Retourne la liste des clés de catalogues actuellement chargés."""
    return list(_get_catalogues().keys())


# ══════════════════════════════════════════════════════════════════════════════
#  CLIENT GEMINI
# ══════════════════════════════════════════════════════════════════════════════

def _get_client() -> Optional[genai.Client]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    return genai.Client(api_key=api_key)


def check_ai_available() -> Tuple[bool, str]:
    """Vérifie que la clé Gemini est présente."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return False, "❌ Variable **GEMINI_API_KEY** manquante."
    return True, f"✅ Gemini configuré ({GEMINI_MODEL})"


# ══════════════════════════════════════════════════════════════════════════════
#  CONSTRUCTION DU PROMPT SYSTÈME
# ══════════════════════════════════════════════════════════════════════════════

def _build_keyword_section(catalogue: dict) -> str:
    """Génère le bloc catalogue d'un resource pour le prompt système."""
    lines = []
    name        = catalogue.get("name", "inconnu")
    description = catalogue.get("description", "")

    lines.append(f"\n### Resource : {name}")
    if description:
        lines.append(f"  Description : {description}")

    for kw in catalogue.get("keywords", []):
        kw_name    = kw.get("name", "")
        args       = kw.get("args", [])
        doc        = kw.get("doc", "")
        robot_call = kw.get("robot_call", "")
        example    = kw.get("example", "")

        lines.append(f"\n  KEYWORD    : {kw_name}")
        lines.append(f"  ARGS       : {', '.join(args) if args else '(aucun)'}")
        if doc:
            lines.append(f"  DOC        : {doc}")
        if robot_call:
            lines.append(f"  APPEL RF   : {robot_call}")
        if example:
            lines.append(f"  EXEMPLE    : {example}")

    rules = catalogue.get("rules", [])
    if rules:
        lines.append(f"\n  RÈGLES spécifiques à {name} :")
        for r in rules:
            lines.append(f"    • {r}")

    return "\n".join(lines)


def build_system_prompt(selected_resource_names: List[str]) -> str:
    """
    Construit le prompt système complet en combinant plusieurs catalogues.

    Paramètres
    ----------
    selected_resource_names : clés de catalogues à inclure
                              ex: ['PGETAB/pgetab-keywords']
    """
    catalogue_sections = []
    for rname in selected_resource_names:
        cat = _get_catalogues().get(rname)
        if cat:
            catalogue_sections.append(_build_keyword_section(cat))
        else:
            logger.warning(f"Catalogue inconnu ignoré dans le prompt : {rname}")

    catalogue_str = (
        "\n".join(catalogue_sections)
        if catalogue_sections
        else "  (aucun catalogue chargé — relancez Initialiser / Rafraîchir)"
    )

    return f"""Tu es un expert en automatisation de tests Robot Framework avec SikuliLibrary.
Ta mission : convertir chaque étape Gherkin / texte libre en keyword EXACT du catalogue ci-dessous.

══════════════════════════════════════════════
CATALOGUE DES KEYWORDS DISPONIBLES
══════════════════════════════════════════════
{catalogue_str}

══════════════════════════════════════════════
RÈGLES DE GÉNÉRATION — RESPECTER STRICTEMENT
══════════════════════════════════════════════

R1 — VALEURS CONCRÈTES DANS LE KEYWORD
  Le champ "keyword" du JSON doit contenir les VALEURS RÉELLES, jamais les variables génériques.
  ✅ CORRECT   : "keyword": "saisis\tadmin\tchamp_login"
  ❌ INCORRECT : "keyword": "saisis\t${{texte}}\t${{nom_image}}"

R2 — SÉPARATEUR : TABULATION (\\t) OBLIGATOIRE
  Entre le nom du keyword et chaque argument : une TABULATION, pas des espaces, pas des guillemets.
  ✅ CORRECT   : "saisis\tadmin\tchamp_utilisateur"
  ✅ CORRECT   : "pause\t4s"
  ✅ CORRECT   : "clique\tbouton_login"
  ❌ INCORRECT : "saisis \"admin\" \"champ_utilisateur\""
  ❌ INCORRECT : "pause \"4s\""
  ❌ INCORRECT : "clique \"bouton_login\""
  Les guillemets autour des arguments sont INTERDITS sauf pour les keywords embedded (R3).

R3 — KEYWORD EMBEDDED (syntaxe BDD dans le nom)
  Pour les keywords dont le nom contient les valeurs (ex: saisis "..." dans le champ "..."),
  interpoler les valeurs DIRECTEMENT dans le nom du keyword.
  Les guillemets font partie du NOM du keyword, pas des args.
  Exemple : texte="admin", label="label_user"
    → "keyword": "saisis \\"admin\\" dans le champ \\"label_user\\""

R4 — NOMS D'IMAGES
  Toujours sans extension .png.
  ✅ champ_utilisateur    ❌ champ_utilisateur.png

R5 — ORDRE DE NAVIGATION MODULE (obligatoire, cumulatif)
  selectionne le module → selectionne le sous module → selectionne le sous sous module
  Ne jamais sauter un niveau.

R6 — PRÉFIXES GHERKIN — L'IA LES CHOISIT INTELLIGEMMENT
  Tu dois attribuer le bon préfixe Gherkin à chaque étape selon sa SÉMANTIQUE :
    Given  → précondition, initialisation, mise en place du contexte
    When   → action principale déclenchante (la plus importante du scénario)
    Then   → assertion, vérification du résultat attendu
    And    → continuation de l'étape précédente (même nature que la précédente)
    But    → exception, cas contraire (rare)

  Règles pratiques :
    • "lance pgetab" → toujours Given (c'est la précondition)
    • "verification" → toujours Then (c'est l'assertion)
    • "pause" seul → And (continuation, jamais When ni Then)
    • Premier "clique" ou "saisis" significatif → When
    • Les suivants → And
    • Ne pas mettre Then sur une pause ou un saisis

  Le préfixe est retourné dans le champ "prefix" du JSON.

R7 — RESOURCE D'ORIGINE
  Indiquer dans "module" la clé exacte du catalogue (ex: "PGETAB/pgetab-keywords").

R8 — CONFIANCE
  HIGH   = correspondance évidente
  MEDIUM = probable, à vérifier
  LOW    = approximative

R9 — PAS DE CORRESPONDANCE
  matched=false, keyword=null, suggestion=keyword le plus proche.

══════════════════════════════════════════════
FORMAT DE SORTIE — JSON STRICT, SANS MARKDOWN
══════════════════════════════════════════════

{{
  "test_name": "Nom lisible du cas de test",
  "resources_used": ["PGETAB/pgetab-keywords"],
  "steps": [
    {{
      "original":   "je lance l'application",
      "prefix":     "Given",
      "keyword":    "lance pgetab",
      "args":       [],
      "module":     "PGETAB/pgetab-keywords",
      "confidence": "HIGH",
      "matched":    true
    }},
    {{
      "original":   "je saisis admin dans le champ utilisateur",
      "prefix":     "When",
      "keyword":    "saisis\tadmin\tchamp_utilisateur",
      "args":       [],
      "module":     "PGETAB/pgetab-keywords",
      "confidence": "HIGH",
      "matched":    true
    }},
    {{
      "original":   "étape sans correspondance",
      "prefix":     "And",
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
}}

IMPORTANT :
  - "args" est TOUJOURS [] — les valeurs sont déjà dans "keyword" séparées par \\t
  - "prefix" est TOUJOURS renseigné même pour les étapes non mappées
  - Le séparateur entre keyword et args est \\t (tabulation), JAMAIS des guillemets
Réponds UNIQUEMENT en JSON valide, sans balises markdown, sans aucun commentaire."""


# ══════════════════════════════════════════════════════════════════════════════
#  MODE A / MODE B — DÉTECTION ET PARSEUR DIRECT
# ══════════════════════════════════════════════════════════════════════════════

def _build_keyword_index(available: List[str]) -> Dict[str, dict]:
    """
    Construit un index à plat nom_keyword → catalogue_key
    pour la recherche rapide en Mode B.
    """
    index = {}
    for cat_key in available:
        cat = _get_catalogues().get(cat_key, {})
        for kw in cat.get("keywords", []):
            name = kw.get("name", "").lower().strip()
            index[name] = {"cat_key": cat_key, "kw": kw}
    return index


def _detect_mode(text: str, available: List[str]) -> str:
    """
    Détecte si le texte est en Mode B (keywords directs) ou Mode A (texte naturel).

    Mode B : la majorité des lignes commencent par un keyword connu du catalogue.
    Mode A : texte naturel, phrases en langage humain.

    Retourne "B" ou "A".
    """
    index = _build_keyword_index(available)
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if not lines:
        return "A"

    matched_count = 0
    for line in lines:
        # Ignorer les préfixes Gherkin éventuels
        clean = re.sub(
            r'^(Given|When|Then|And|But|Étant donné|Quand|Alors|Et|Mais)\s+',
            '', line, flags=re.IGNORECASE
        ).strip()
        # Extraire le keyword candidate (avant le premier séparateur)
        candidate = re.split(r'\t| {2,}|\s', clean)[0].lower().strip()
        if candidate in index:
            matched_count += 1

    ratio = matched_count / len(lines)
    mode = "B" if ratio >= 0.5 else "A"
    logger.info(f"Mode détecté : {mode} ({matched_count}/{len(lines)} lignes matchent)")
    logger.debug(f"_detect_mode : ratio={ratio:.2f} lignes={len(lines)} matched={matched_count} index_keys={list(index.keys())[:5]}")
    return mode


def _parse_direct_keywords(text: str, available: List[str]) -> List[dict]:
    """
    Mode B — Parse directement chaque ligne comme un appel keyword RF.

    Format attendu par ligne :
      keyword_name    arg1    arg2     (séparateur : TAB ou 2+ espaces)
      ou
      saisis "valeur" dans le champ "label"   (keyword embedded)

    Retourne la liste des steps (sans prefix — assigné ensuite par Gemini).
    """
    index = _build_keyword_index(available)
    steps = []

    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue

        # Supprimer préfixe Gherkin si l'utilisateur en a mis un
        clean = re.sub(
            r'^(Given|When|Then|And|But|Étant donné|Quand|Alors|Et|Mais)\s+',
            '', line, flags=re.IGNORECASE
        ).strip()

        # Tenter de matcher un keyword connu
        # Stratégie : tester du plus long au plus court (keywords multi-mots)
        matched_kw = None
        matched_key = None
        remaining_args = ""

        # Trier les keywords par longueur décroissante pour prioriser les multi-mots
        for kw_name in sorted(index.keys(), key=len, reverse=True):
            if clean.lower().startswith(kw_name):
                rest = clean[len(kw_name):]
                # Vérifier que c'est bien une séparation (tab, espaces, guillemet, ou fin)
                if rest == "" or rest.startswith("\t") or rest.startswith(" ") or rest.startswith('"'):
                    matched_kw = kw_name
                    matched_key = index[kw_name]["cat_key"]
                    remaining_args = rest.strip()
                    break

        if matched_kw:
            # Reconstruire le keyword avec TAB comme séparateur
            if remaining_args:
                if remaining_args.startswith('"'):
                    # Keyword embedded : espace simple, pas de TAB
                    keyword_final = f"{index[matched_kw]['kw']['name']} {remaining_args}"
                else:
                    # Keyword normal : normaliser séparateurs en TAB
                    args_normalized = re.sub(r'\s+', '\t', remaining_args)
                    keyword_final = f"{index[matched_kw]['kw']['name']}\t{args_normalized}"
            else:
                keyword_final = index[matched_kw]['kw']['name']

            steps.append({
                "original":   line,
                "prefix":     "",          # Sera rempli par _assign_gherkin_prefixes
                "keyword":    keyword_final,
                "args":       [],
                "module":     matched_key,
                "confidence": "HIGH",
                "matched":    True,
            })
        else:
            steps.append({
                "original":   line,
                "prefix":     "And",
                "keyword":    None,
                "args":       [],
                "module":     None,
                "confidence": None,
                "matched":    False,
                "suggestion": None,
            })

    return steps


def _assign_gherkin_prefixes(
    steps: List[dict],
    available: List[str],
    model: str = None,
) -> List[dict]:
    """
    Appel Gemini minimal : reçoit la liste des keywords identifiés,
    retourne les mêmes steps avec le champ "prefix" renseigné intelligemment.
    """
    client       = _get_client()
    active_model = model or GEMINI_MODEL

    # Construire la liste des keywords pour le prompt
    kw_list = "\n".join(
        f"{i+1}. {s['keyword'] or s['original']}"
        for i, s in enumerate(steps)
    )

    # Contexte des règles depuis les catalogues
    rules_lines = []
    for cat_key in available:
        cat = _get_catalogues().get(cat_key, {})
        for r in cat.get("rules", []):
            rules_lines.append(f"  • {r}")
    rules_str = "\n".join(rules_lines) if rules_lines else "  (aucune règle spécifique)"

    prompt = f"""Tu es un expert Robot Framework et Gherkin BDD.
Attribue le bon préfixe Gherkin à chaque étape selon sa SÉMANTIQUE.

RÈGLES :
  • Given  → précondition, initialisation (ex: lance pgetab)
  • When   → action principale déclenchante (premier clique ou saisis significatif)
  • Then   → assertion, vérification (ex: verification)
  • And    → continuation de l'étape précédente
  • "lance pgetab" → toujours Given
  • "verification" → toujours Then
  • "pause" → And (jamais When ni Then)
  • Ne pas mettre Then sur une pause ou un saisis

RÈGLES MÉTIER :
{rules_str}

LISTE DES ÉTAPES (dans l'ordre) :
{kw_list}

Réponds UNIQUEMENT avec un tableau JSON (sans markdown) :
[
  {{"index": 1, "prefix": "Given"}},
  {{"index": 2, "prefix": "And"}},
  ...
]"""

    try:
        response = client.models.generate_content(
            model=active_model,
            contents=prompt,
        )
        raw   = response.text or ""
        clean = re.sub(r"```json|```", "", raw).strip()
        data  = json.loads(clean)

        # Appliquer les préfixes retournés
        prefix_map = {item["index"]: item["prefix"] for item in data}
        for i, step in enumerate(steps):
            step["prefix"] = prefix_map.get(i + 1, "And")

    except Exception as e:
        logger.warning(f"_assign_gherkin_prefixes : erreur Gemini ({e}) — fallback And/Given")
        # Fallback simple si Gemini échoue
        for i, step in enumerate(steps):
            if i == 0:
                step["prefix"] = "Given"
            elif step.get("keyword", "") and "verification" in (step.get("keyword") or "").lower():
                step["prefix"] = "Then"
            else:
                step["prefix"] = "And"

    return steps


# ══════════════════════════════════════════════════════════════════════════════
#  MAPPING PRINCIPAL
# ══════════════════════════════════════════════════════════════════════════════

def map_steps_to_keywords(
    user_text: str,
    selected_resource_names: List[str] = None,
    model: str = None,
) -> Tuple[Optional[Dict], str]:
    """
    Mappe le texte utilisateur sur les keywords Robot Framework.

    Mode A (texte naturel)  → Gemini mappe et attribue les préfixes
    Mode B (keywords directs) → Parseur direct + Gemini pour les préfixes uniquement
    """
    ok, msg = check_ai_available()
    if not ok:
        return None, msg

    if not selected_resource_names:
        selected_resource_names = list_known_resources()

    if not selected_resource_names:
        return None, (
            "❌ Aucun catalogue chargé. "
            "Cliquez sur Initialiser / Rafraîchir dans la barre latérale."
        )

    available = [r for r in selected_resource_names if r in _get_catalogues()]
    if not available:
        return None, (
            f"❌ Aucun catalogue connu pour : {selected_resource_names}. "
            f"Catalogues disponibles : {list_known_resources()}"
        )

    # ── Détection du mode ────────────────────────────────────────────────────
    mode = _detect_mode(user_text, available)

    # ── Mode B : parseur direct + Gemini pour les préfixes uniquement ────────
    if mode == "B":
        logger.info("Mode B activé — parseur direct keywords RF")
        steps = _parse_direct_keywords(user_text, available)
        steps = _assign_gherkin_prefixes(steps, available, model)

        # Déduire les resources utilisées depuis les steps
        resources_used = list({
            s["module"] for s in steps if s.get("module")
        })

        result = {
            "test_name":     "Cas de test",
            "resources_used": resources_used or available,
            "steps":          steps,
            "has_unmatched":  any(not s.get("matched") for s in steps),
            "warnings":       [],
        }
        logger.debug(f"Mode B résultat : {json.dumps(result, ensure_ascii=False, indent=2)}")
        return result, ""

    # ── Mode A : Gemini mappe tout ────────────────────────────────────────────
    logger.info("Mode A activé — mapping Gemini complet")
    client        = _get_client()
    active_model  = model or GEMINI_MODEL
    system_prompt = build_system_prompt(available)

    full_prompt = (
        system_prompt
        + "\n\nVoici le cas de test à convertir :\n\n---\n"
        + user_text.strip()
        + "\n---\n\nRéponds UNIQUEMENT en JSON valide, sans markdown."
    )

    models_to_try = [active_model]
    fallback = (
        "models/gemini-2.5-flash"
        if any(x in active_model for x in ["flash-lite", "flash-8b"])
        else "models/gemini-2.0-flash-lite"
    )
    if fallback not in models_to_try:
        models_to_try.append(fallback)

    last_error = ""
    for attempt_model in models_to_try:
        for attempt in range(1, 4):
            try:
                logger.info(f"Appel Gemini ({attempt_model}) — tentative {attempt}/3...")
                response = client.models.generate_content(
                    model=attempt_model,
                    contents=full_prompt,
                )
                raw = response.text
                if not raw:
                    last_error = "Gemini a retourné une réponse vide."
                    continue

                clean  = re.sub(r"```json|```", "", raw).strip()
                result = json.loads(clean)
                logger.debug(f"JSON brut Gemini : {json.dumps(result, ensure_ascii=False, indent=2)}")
                if attempt_model != active_model:
                    logger.info(f"Succès avec fallback : {attempt_model}")
                return result, ""

            except json.JSONDecodeError as e:
                logger.error(f"JSON invalide : {e}")
                last_error = f"JSON invalide : {e}"
                break

            except Exception as e:
                err_str = str(e)
                if any(code in err_str for code in ["503", "UNAVAILABLE", "429"]):
                    import time
                    wait = 2 ** attempt
                    logger.warning(f"{attempt_model} indisponible — attente {wait}s...")
                    time.sleep(wait)
                    last_error = err_str
                else:
                    logger.error(f"Erreur Gemini : {e}")
                    return None, f"❌ Erreur Gemini : `{e}`"

    return None, f"❌ Tous les modèles indisponibles. Dernière erreur : `{last_error}`"


# ══════════════════════════════════════════════════════════════════════════════
#  GÉNÉRATION DU SCRIPT .ROBOT
# ══════════════════════════════════════════════════════════════════════════════


def _resolve_resource_path(catalogue_key: str) -> str:
    """
    Retourne le chemin Resource relatif pour le bloc *** Settings ***.

    Le préfixe projet (ex: "PGETAB/") est une clé interne uniquement.
    Il ne doit JAMAIS apparaître dans le chemin du script .robot.

    Ex: "PGETAB/pgetab-keywords" → "../resources/pgetab-keywords.resource"
    Ex: "pgetab-keywords"        → "../resources/pgetab-keywords.resource"
    """
    cat = _get_catalogues().get(catalogue_key)
    if cat and cat.get("resource_path"):
        # resource_path est déjà calculé proprement dans load_project_resources
        return cat["resource_path"]
    # Fallback : extraire le stem (partie après le dernier "/")
    stem = catalogue_key.split("/")[-1]
    return f"../resources/{stem}.resource"


def generate_robot_script(
    mapping_result: Dict,
    selected_resource_names: List[str] = None,
    documentation: str = "",
) -> str:
    """
    Génère un script .robot au format standardisé.

    En-tête :
    *** Settings ***
    Resource         ../resources/pgetab-keywords.resource
    Library          OperatingSystem

    Suite Setup     Start Sikuli Process
    Suite Teardown  Stop Remote Server

    *** Variables ***
    ${IMAGE_PATH}    ${CURDIR}${/}images

    *** Test Cases ***
    Nom du cas de test
        [Documentation]    Automatisation du cas de test  <description>
        Given lance pgetab
        When clique    bouton_connexion
        And saisis    admin    champ_login
        Then verification    icone_accueil
    """
    lines = []

    # Resources effectivement utilisées (priorité à ce que l'IA a détecté)
    resources_used = (
        mapping_result.get("resources_used")
        or selected_resource_names
        or list_known_resources()
    )

    # ── *** Settings *** ─────────────────────────────────────────────────────
    lines.append("*** Settings ***")
    for rname in resources_used:
        path = _resolve_resource_path(rname)
        lines.append(f"Resource         {path}")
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
        r'[^\w\s\-àâäéèêëîïôùûüçÀÂÄÉÈÊËÎÏÔÙÛÜÇ]', '',
        mapping_result.get("test_name", "Cas de test")
    ).strip()
    lines.append(test_name)

    doc = (
        documentation.strip()
        if documentation
        else mapping_result.get("test_name", "Cas de test généré via Assist-Scripting")
    )
    lines.append(f"    [Documentation]    Automatisation du cas de test  {doc}")
    lines.append("")

    all_steps       = mapping_result.get("steps", [])
    matched_steps   = [s for s in all_steps if s.get("matched", False)]
    unmatched_steps = [s for s in all_steps if not s.get("matched", False)]

    # Commentaires pour les étapes non mappées
    for step in unmatched_steps:
        lines.append(f"    # ⚠️ NON MAPPÉ : {step.get('original', '')}")
        if step.get("suggestion"):
            lines.append(f"    # 💡 Suggestion : {step['suggestion']}")

    if unmatched_steps and matched_steps:
        lines.append("")

    # Étapes mappées — préfixe Gherkin fourni par l'IA, séparateur TAB
    for step in matched_steps:
        # L'IA retourne le préfixe dans step["prefix"]
        # Fallback "And" si absent (ne devrait pas arriver)
        prefix     = step.get("prefix", "And").strip()
        keyword    = step.get("keyword", "")
        confidence = step.get("confidence", "HIGH")

        # Remplacer les séparateurs espaces multiples par TAB dans le keyword
        # (au cas où l'IA aurait mis des espaces entre keyword et args)
        keyword_tabbed = re.sub(r" {2,}", "\t", keyword)


        step_line = f"    {prefix} {keyword_tabbed}"

        if confidence == "LOW":
            step_line += "\t# ⚠️ confiance faible"
        elif confidence == "MEDIUM":
            step_line += "\t# ℹ️ à vérifier"

        lines.append(step_line)

    lines.append("")

    for w in mapping_result.get("warnings", []):
        lines.append(f"# ⚠️ {w}")

    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
#  ANALYSE DE QUALITÉ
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


# ══════════════════════════════════════════════════════════════════════════════
#  UTILITAIRES
# ══════════════════════════════════════════════════════════════════════════════

def get_resource_summary() -> str:
    """Résumé lisible de tous les catalogues actuellement chargés."""
    if not _get_catalogues():
        return "📦 Aucun catalogue chargé — cliquez sur Initialiser / Rafraîchir."
    lines = ["📦 Catalogues chargés :"]
    for key, cat in _get_catalogues().items():
        count = len(cat.get("keywords", []))
        lines.append(f"  • {key} ({count} keywords) → {cat.get('resource_path', '?')}")
    return "\n".join(lines)
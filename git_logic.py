"""
git_logic.py
------------
Gestionnaire Git pour Robot Bridge.
Gere : Clone, Pull, Scan keywords, Scan images, Push vers /scripts/
Support multi-projets : EGESTI/, PGETAB/, etc.

Nouveautes v2 :
  - list_image_folders(project)           : scan recursif de /{project}/images/
  - create_new_directory(project, ...)    : creation physique + .gitkeep + commit/push
  - upload_image_to_git(image_file, ...)  : upload PNG cible + commit/push
"""

import os
import re
import logging
from pathlib import Path
from typing import Dict, List, Tuple, Optional

import git
from git import Repo, GitCommandError, InvalidGitRepositoryError
from filelock import FileLock, Timeout

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

LOCAL_REPO_PATH = Path("/tmp/robot_repo")
REPO_LOCK      = FileLock("/tmp/robot_repo.lock", timeout=30)
RESOURCES_DIR   = "resources"
IMAGES_DIR      = "images"
TESTS_DIR       = "scripts"


# ══════════════════════════════════════════════════════════════════════════════
#  HELPERS
# ══════════════════════════════════════════════════════════════════════════════

def _build_authenticated_url(repo_url: str, token: str) -> str:
    if not repo_url.startswith("https://"):
        return repo_url
    if "gitlab" in repo_url.lower():
        return repo_url.replace("https://", f"https://oauth2:{token}@")
    return repo_url.replace("https://", f"https://{token}@")


def _ensure_tests_dir(repo: Repo, project: str = None) -> Path:
    """Cree et retourne le dossier scripts/ du projet cible."""
    if project and project != ".":
        tests_path = Path(repo.working_dir) / project / TESTS_DIR
    else:
        tests_path = Path(repo.working_dir) / TESTS_DIR
    tests_path.mkdir(parents=True, exist_ok=True)
    return tests_path


def _get_images_root(project: str) -> Path:
    """Retourne le chemin absolu du dossier images/ du projet."""
    if project == ".":
        return LOCAL_REPO_PATH / IMAGES_DIR
    return LOCAL_REPO_PATH / project / IMAGES_DIR


# ══════════════════════════════════════════════════════════════════════════════
#  CLONE / PULL
# ══════════════════════════════════════════════════════════════════════════════

def clone_or_pull_repo() -> Tuple[Optional[Repo], str]:
    repo_url = os.environ.get("GIT_REPO_URL", "").strip()
    token    = os.environ.get("GIT_TOKEN", "").strip()

    if not repo_url:
        return None, "❌ Variable d'environnement **GIT_REPO_URL** manquante."
    if not token:
        return None, "❌ Variable d'environnement **GIT_TOKEN** manquante."

    auth_url = _build_authenticated_url(repo_url, token)

    try:                                          # ← AJOUT
        with REPO_LOCK:                           # ← AJOUT

            if not LOCAL_REPO_PATH.exists():
                try:
                    logger.info(f"Clonage du depot vers {LOCAL_REPO_PATH}...")
                    repo = Repo.clone_from(auth_url, LOCAL_REPO_PATH)
                    return repo, f"✅ Depot clone avec succes depuis `{repo_url}`"
                except GitCommandError as e:
                    return None, f"❌ Echec du clonage : `{e.stderr.strip()}`"

            try:
                repo = Repo(LOCAL_REPO_PATH)
                with repo.remotes.origin.config_writer as cw:
                    cw.set("url", auth_url)

                logger.info("Depot existant — fetch + reset --hard...")
                repo.remotes.origin.fetch()
                branch = repo.active_branch.name
                repo.git.reset("--hard", f"origin/{branch}")

                sha = repo.head.commit.hexsha[:7]
                return repo, f"✅ Depot synchronise sur `{branch}` @ `{sha}`"

            except InvalidGitRepositoryError:
                import shutil
                logger.warning("Depot corrompu — suppression et re-clonage...")
                shutil.rmtree(LOCAL_REPO_PATH, ignore_errors=True)
                try:
                    repo = Repo.clone_from(auth_url, LOCAL_REPO_PATH)
                    return repo, f"✅ Depot re-clone avec succes depuis `{repo_url}`"
                except GitCommandError as e:
                    return None, f"❌ Echec du re-clonage : `{e.stderr.strip()}`"
            except GitCommandError as e:
                return None, f"❌ Echec du pull : `{e.stderr.strip()}`"

    except Timeout:                               # ← AJOUT
        return None, "⏳ Une autre opération Git est en cours — réessayez dans quelques secondes."


# ══════════════════════════════════════════════════════════════════════════════
#  SCAN DES KEYWORDS
# ══════════════════════════════════════════════════════════════════════════════

def parse_keywords_from_resource(file_path: Path) -> List[Dict]:
    """
    Parse un fichier .resource et extrait les keywords sous *** Keywords ***.
    Retourne une liste de dicts : {"name": str, "args": [str, ...]}
    """
    keywords: List[Dict]       = []
    in_keywords_section: bool  = False
    current_kw: Optional[Dict] = None

    try:
        text = file_path.read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        logger.warning(f"Impossible de lire {file_path}: {e}")
        return []

    for line in text.splitlines():
        stripped = line.strip()

        if re.match(r'^\*+\s*(Keywords?)\s*\*+', stripped, re.IGNORECASE):
            if current_kw:
                keywords.append(current_kw)
                current_kw = None
            in_keywords_section = True
            continue

        if re.match(r'^\*+\s*(Settings?|Variables?|Test Cases?|Tasks?)\s*\*+', stripped, re.IGNORECASE):
            if current_kw:
                keywords.append(current_kw)
                current_kw = None
            in_keywords_section = False
            continue

        if not in_keywords_section:
            continue

        if line and not line[0].isspace() and not stripped.startswith("#"):
            if current_kw:
                keywords.append(current_kw)
            kw_name = stripped.split("  #")[0].strip()
            current_kw = {"name": kw_name, "args": []} if kw_name else None
            continue

        if current_kw and stripped.lower().startswith("[arguments]"):
            args_part = re.sub(r'^\[arguments\]', '', stripped, flags=re.IGNORECASE).strip()
            raw_args  = re.split(r'\s{2,}|\t', args_part)
            current_kw["args"] = [
                a.strip() for a in raw_args
                if re.match(r'^[\$@&]\{.+\}$', a.strip())
            ]

    if current_kw:
        keywords.append(current_kw)

    return keywords


def get_projects() -> List[str]:
    """
    Retourne la liste des projets detectes dans le depot.
    Un projet est un sous-dossier contenant un dossier 'resources/'.
    """
    projects = []
    if (LOCAL_REPO_PATH / RESOURCES_DIR).exists():
        projects.append(".")
    for subdir in sorted(LOCAL_REPO_PATH.iterdir()):
        if subdir.is_dir() and (subdir / RESOURCES_DIR).exists():
            projects.append(subdir.name)
    return projects


def scan_all_keywords(project: str = None) -> Dict[str, List[Dict]]:
    """
    Scanne les fichiers .resource et retourne {module: [{"name": ..., "args": [...]}]}.

    - project=None    : scanne tous les projets
    - project="."     : racine /resources/ uniquement
    - project="EGESTI": /EGESTI/resources/ uniquement
    """
    projects_to_scan: List[str] = [project] if project is not None else get_projects()

    if not projects_to_scan:
        logger.warning(f"Aucun dossier resources/ trouve dans {LOCAL_REPO_PATH}")
        return {}

    result: Dict[str, List[Dict]] = {}

    for proj in projects_to_scan:
        if proj == ".":
            resources_path = LOCAL_REPO_PATH / RESOURCES_DIR
            prefix = ""
        else:
            resources_path = LOCAL_REPO_PATH / proj / RESOURCES_DIR
            prefix = f"{proj}/"

        if not resources_path.exists():
            continue

        for resource_file in sorted(resources_path.rglob("*.resource")):
            module_key = f"{prefix}{resource_file.relative_to(resources_path).with_suffix('')}"
            keywords   = parse_keywords_from_resource(resource_file)
            if keywords:
                result[module_key] = keywords
                total_with_args = sum(1 for k in keywords if k["args"])
                logger.info(f"  {module_key}: {len(keywords)} keywords ({total_with_args} avec arguments)")

    return result


# ══════════════════════════════════════════════════════════════════════════════
#  SCAN DES IMAGES SIKULI
# ══════════════════════════════════════════════════════════════════════════════

def scan_images(project: str = None) -> List[str]:
    """
    Liste les fichiers images (sous-dossiers inclus via rglob).
    Retourne uniquement les noms de fichiers (sans chemin).

    - project=None    : toutes les images de tous les projets
    - project="."     : /images/ a la racine
    - project="EGESTI": /EGESTI/images/ (sous-dossiers inclus)
    """
    extensions = {".png", ".jpg", ".jpeg", ".bmp", ".gif"}

    if project == ".":
        images_path = LOCAL_REPO_PATH / IMAGES_DIR
        if not images_path.exists():
            return []
        return sorted({f.name for f in images_path.rglob("*") if f.suffix.lower() in extensions})

    if project is not None:
        images_path = LOCAL_REPO_PATH / project / IMAGES_DIR
        if not images_path.exists():
            return []
        return sorted({f.name for f in images_path.rglob("*") if f.suffix.lower() in extensions})

    # Tous les projets
    all_images: set = set()
    for proj in get_projects():
        base = LOCAL_REPO_PATH / IMAGES_DIR if proj == "." else LOCAL_REPO_PATH / proj / IMAGES_DIR
        if base.exists():
            for f in base.rglob("*"):
                if f.suffix.lower() in extensions:
                    all_images.add(f.name)
    return sorted(all_images)


def extract_images_from_script(robot_script: str, project: str = None, kw_image_args: dict = None) -> List[str]:
    """
    Extrait les noms d'images référencées dans un script .robot.
    Utilise parse_image_args_from_resources() pour construire dynamiquement
    le dictionnaire {keyword: [index_args_image]}.
    """
    images = set()

    # Dictionnaire dynamique depuis les .resource
    if kw_image_args is None:
        kw_image_args = parse_image_args_from_resources(project=project)

    gherkin_re = re.compile(
        r'^(Given|When|Then|And|But'
        r'|Etant donn[eé]e?\s+que|Etant donn[eé]e?'
        r'|Quand|Lorsque|Alors|Et|Mais|Sachant que)\s+',
        re.IGNORECASE
    )

    for line in robot_script.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("*"):
            continue

        # Retirer le préfixe Gherkin
        clean = gherkin_re.sub("", stripped).strip()

        # Stratégie 1 : extension image citée directement dans la ligne
        for f in re.findall(r'[\w\-\.]+\.(?:png|jpg|jpeg|bmp|gif)', clean, re.IGNORECASE):
            images.add(f)

        # Stratégie 2 : arguments séparés par des espaces (ex: clique    bouton_login)
        parts = re.split(r'\s{2,}|\t', clean)
        kw    = parts[0].strip().lower() if parts else ""
        args  = [p.strip() for p in parts[1:] if p.strip()]

        if kw in kw_image_args:
            for idx in kw_image_args[kw]:
                if idx < len(args):
                    arg = args[idx].strip('"')
                    if arg and not arg.startswith("$"):
                        if not any(arg.lower().endswith(e)
                                   for e in (".png", ".jpg", ".jpeg", ".bmp", ".gif")):
                            arg = arg + ".png"
                        images.add(arg)

        # Stratégie 3 : embedded arguments (ex: saisis "texte" dans le champ "label_nom")
        for kw_pattern, img_indexes in kw_image_args.items():
            if '""' not in kw_pattern:
                continue

            quoted_values = re.findall(r'"([^"]*)"', clean)
            kw_normalized = re.sub(r'"[^"]*"', '""', clean).strip().lower()
            kw_pattern_c  = kw_pattern.strip().lower()

            # Comparaison exacte plutôt que startswith
            if kw_normalized != kw_pattern_c:
                continue

            for idx in img_indexes:
                if idx < len(quoted_values):
                    arg = quoted_values[idx].strip()
                    if arg and not arg.startswith("$"):
                        if not any(arg.lower().endswith(e)
                                   for e in (".png", ".jpg", ".jpeg", ".bmp", ".gif")):
                            arg = arg + ".png"
                        images.add(arg)
            break

    return sorted(images)


def validate_images_in_script(robot_script: str, project: str = None, kw_image_args: dict = None) -> Tuple[List[str], List[str]]:
    """
    Verifie que les images referencees dans le script existent dans le projet.

    Recherche recursive via rglob dans tous les sous-dossiers de /{project}/images/,
    garantissant que les images sont trouvees peu importe leur profondeur
    (ex: images/Module_Eleves/SM_Inscription/btn_valider.png).

    Retourne (ok, manquantes).
    """
    extensions = {".png", ".jpg", ".jpeg", ".bmp", ".gif"}

    # Construction de l'ensemble des noms de fichiers disponibles
    # via rglob pour couvrir toute l'arborescence images/
    available_names: set = set()

    if project is None:
        # Tous les projets
        for proj in get_projects():
            base = LOCAL_REPO_PATH / IMAGES_DIR if proj == "." else LOCAL_REPO_PATH / proj / IMAGES_DIR
            if base.exists():
                for f in base.rglob("*"):
                    if f.suffix.lower() in extensions:
                        available_names.add(f.name)
    else:
        base = _get_images_root(project)
        if base.exists():
            for f in base.rglob("*"):
                if f.suffix.lower() in extensions:
                    available_names.add(f.name)

    cited   = extract_images_from_script(robot_script, project=project, kw_image_args=kw_image_args)
    ok      = [img for img in cited if img in available_names]
    missing = [img for img in cited if img not in available_names]
    return ok, missing


def parse_image_args_from_resources(project: str = None) -> dict:
    """
    Parse les fichiers .resource du projet pour construire dynamiquement
    le dictionnaire {keyword: [index_args_image]}.

    - S'arrête dès que la section # Mots-clés Techniques est atteinte
    - Parse uniquement les keywords fonctionnels (# Keywords Fonctionnel ou *** Keywords Fonctionnel ***)
    - Gère les embedded arguments : saisis "${texte}" dans le champ "${image_label}"
    - Gère les keywords embedded sans bloc [Arguments]
    - Un argument est image si son nom contient : image, bouton, icone, img, screenshot
    - Merge les index si un keyword est défini dans plusieurs .resource

    Retourne :
        {
            "clique":                [0],
            "saisis":                [1],
            "verification":          [0],
            'saisis "" dans le champ ""': [1],
        }
    """
    IMAGE_ARG_KEYWORDS = {"image", "bouton", "icone", "img", "screenshot"}

    kw_image_args = {}

    projects_to_scan = [project] if project is not None else get_projects()

    def _normalize_kw_name(kw_name: str) -> str:
        """Normalise un nom de keyword en remplaçant les variables par \"\"."""
        # Passe 1 : "${var}" (quoté)  → ""
        result = re.sub(r'"\$\{[^}]+\}"', '""', kw_name)
        # Passe 2 : ${var} (non quoté) → ""  (couvre les embedded sans guillemets)
        result = re.sub(r'\$\{[^}]+\}', '""', result)
        return result.strip().lower()

    def _try_save_embedded(kw_name: str | None) -> None:
        """
        Sauvegarde un keyword embedded qui n'a pas de bloc [Arguments] explicite.
        Appelé à chaque transition de contexte (nouveau keyword, section, ligne vide).
        """
        if not kw_name:
            return
        embedded = re.findall(r'\$\{(\w+)\}', kw_name)
        if not embedded:
            return
        kw_clean = _normalize_kw_name(kw_name)
        if kw_clean in kw_image_args:       # déjà sauvegardé via [Arguments]
            return
        img_indexes = [
            i for i, a in enumerate(embedded)
            if any(k in a.lower() for k in IMAGE_ARG_KEYWORDS)
        ]
        if img_indexes:
            kw_image_args[kw_clean] = img_indexes

    def _save_with_merge(kw_clean: str, img_indexes: list) -> None:
        """
        Sauvegarde les index image en mergant si le keyword existe déjà
        (défini dans plusieurs .resource). — Correctif A4
        """
        if kw_clean in kw_image_args:
            merged = sorted(set(kw_image_args[kw_clean]) | set(img_indexes))
            kw_image_args[kw_clean] = merged
        else:
            kw_image_args[kw_clean] = img_indexes

    for proj in projects_to_scan:
        resources_root = (
            LOCAL_REPO_PATH / RESOURCES_DIR
            if proj == "."
            else LOCAL_REPO_PATH / proj / RESOURCES_DIR
        )
        if not resources_root.exists():
            continue

        for resource_file in resources_root.rglob("*.resource"):
            current_kw_name = None
            in_functional   = False

            with open(resource_file, encoding="utf-8", errors="ignore") as f:
                for line in f:
                    raw      = line.rstrip()
                    stripped = raw.strip()

                    # 1. Arrêt technique — avant tout
                    #    Attrape aussi "# Mots-clés Techniques" (commentaire)
                    if "Mots-clés Techniques" in stripped or "Mots-cles Techniques" in stripped:
                        _try_save_embedded(current_kw_name)
                        break

                    # 2. Début section fonctionnelle — AVANT le filtre commentaires
                    #    Attrape : "# Keywords Fonctionnel", "*** Keywords Fonctionnel ***", etc.
                    if re.search(r'keywords\s+fonctionnel', stripped, re.IGNORECASE):
                        _try_save_embedded(current_kw_name)
                        in_functional   = True
                        current_kw_name = None
                        continue

                    # 3. Reset sur tout autre header RF standard
                    if re.match(r'^\*+\s*(Settings?|Variables?|Test Cases?|Tasks?|Keywords?)\s*\*+',
                                stripped, re.IGNORECASE):
                        _try_save_embedded(current_kw_name)
                        in_functional   = False
                        current_kw_name = None
                        continue

                    # 4. Ignorer commentaires et lignes vides — après les checks de section
                    if not stripped or stripped.startswith("#"):
                        _try_save_embedded(current_kw_name)
                        current_kw_name = None
                        continue

                    if not in_functional:
                        continue

                    # Ligne indentée → corps du keyword courant
                    if raw.startswith(" ") or raw.startswith("\t"):
                        if stripped.startswith("[Arguments]"):
                            args_part     = stripped.replace("[Arguments]", "").strip()
                            classic_args  = re.findall(r'\$\{(\w+)\}', args_part)
                            embedded_args = re.findall(r'\$\{(\w+)\}', current_kw_name) if current_kw_name else []

                            # Embedded args = arguments positionnels du nom ; classic = fallback
                            all_args = embedded_args if embedded_args else classic_args

                            img_indexes = [
                                idx for idx, arg in enumerate(all_args)
                                if any(kw in arg.lower() for kw in IMAGE_ARG_KEYWORDS)
                            ]

                            if img_indexes and current_kw_name:
                                kw_clean = _normalize_kw_name(current_kw_name)  # A6 : 2 passes
                                _save_with_merge(kw_clean, img_indexes)          # A4 : merge

                    else:
                        # Nouvelle définition de keyword :
                        # sauvegarder le précédent s'il avait des embedded args sans [Arguments]
                        if not stripped.startswith("*"):
                            _try_save_embedded(current_kw_name)                  # B1
                            current_kw_name = stripped

                else:
                    # Fin de fichier sans break : sauvegarder le dernier keyword
                    _try_save_embedded(current_kw_name)                          # B1

    return kw_image_args

# ══════════════════════════════════════════════════════════════════════════════
#  GESTION DE L'ARBORESCENCE IMAGES  (nouvelles fonctions v2)
# ══════════════════════════════════════════════════════════════════════════════

def list_image_folders(project: str) -> List[str]:
    """
    Scanne recursivement le dossier /{project}/images/ et retourne la liste
    de tous les sous-dossiers existants en chemins relatifs par rapport a images/.

    La racine images/ elle-meme est representee par "." (dot).

    Exemple de retour :
        [".", "Login", "Module_Eleves", "Module_Eleves/SM_Inscription"]

    Args:
        project: Nom du projet (ex: "PGETAB") ou "." pour la racine du depot.

    Returns:
        Liste triee de chemins relatifs. Retourne ["."] si images/ existe
        mais est vide. Retourne [] si images/ n'existe pas.
    """
    images_root = _get_images_root(project)

    if not images_root.exists():
        logger.info(f"list_image_folders: {images_root} inexistant — retour []")
        return []

    folders: List[str] = ["."]  # La racine est toujours incluse

    for item in sorted(images_root.rglob("*")):
        if item.is_dir():
            rel = item.relative_to(images_root).as_posix()
            folders.append(rel)

    return folders


def create_new_directory(
    project: str,
    parent_path: str,
    folder_name: str,
) -> Tuple[bool, str]:
    """
    Cree physiquement un nouveau sous-dossier dans /{project}/images/{parent_path}/,
    y place un fichier .gitkeep, puis effectue add + commit + push.

    Args:
        project:     Nom du projet (ex: "PGETAB") ou "." pour la racine.
        parent_path: Chemin relatif du dossier parent depuis images/
                     (ex: "Module_Eleves/SM_Inscription" ou "." pour la racine images/).
        folder_name: Nom du nouveau dossier a creer (ex: "SM_Reinscription").

    Returns:
        (success: bool, message: str)
    """
    # ── Validation du nom ────────────────────────────────────────────────────
    folder_name = folder_name.strip()
    if not folder_name:
        return False, "❌ Le nom du dossier ne peut pas être vide."

    # Securite : interdire les caracteres dangereux et les traversees de chemin
    if re.search(r'[\\/:*?"<>|]', folder_name) or ".." in folder_name:
        return False, "❌ Nom de dossier invalide (caractères interdits ou traversée de chemin)."

    if not LOCAL_REPO_PATH.exists():
        return False, "❌ Dépôt non cloné. Rafraîchissez la page."

    if not project or project == ".":
        return False, "❌ Sélectionnez un projet spécifique avant de créer un dossier."

    # ── Construction du chemin cible ─────────────────────────────────────────
    images_root = _get_images_root(project)

    if parent_path in (".", "", None):
        target_dir = images_root / folder_name
    else:
        target_dir = images_root / parent_path / folder_name

    if target_dir.exists():
        return False, f"⚠️ Le dossier `{folder_name}` existe déjà dans `{parent_path}`."

    try:
        # ── Creation physique ────────────────────────────────────────────────
        target_dir.mkdir(parents=True, exist_ok=True)
        gitkeep_path = target_dir / ".gitkeep"
        gitkeep_path.write_text("", encoding="utf-8")
        logger.info(f"Dossier cree : {target_dir}")

        # ── Git add + commit + push ──────────────────────────────────────────
        repo = Repo(LOCAL_REPO_PATH)

        # Chemin relatif depuis la racine du repo pour git add
        rel_gitkeep = gitkeep_path.relative_to(LOCAL_REPO_PATH).as_posix()
        repo.index.add([rel_gitkeep])

        if not repo.index.diff("HEAD") and not repo.untracked_files:
            return True, f"ℹ️ Aucun changement détecté (dossier déjà tracé)."

        proj_label = project if project != "." else "racine"
        commit_msg = f"feat(images): creation du dossier {folder_name} dans {parent_path} [{proj_label}]"
        repo.index.commit(commit_msg)

        push_info = repo.remotes.origin.push()
        for info in push_info:
            if info.flags & info.ERROR:
                return False, f"❌ Erreur push : {info.summary}"

        display_path = (
            f"{project}/images/{parent_path}/{folder_name}"
            if parent_path not in (".", "")
            else f"{project}/images/{folder_name}"
        )
        return True, f"✅ Dossier `{display_path}` créé et poussé avec succès."

    except GitCommandError as e:
        return False, f"❌ Erreur Git : `{e.stderr.strip()}`"
    except Exception as e:
        return False, f"❌ Erreur inattendue : `{str(e)}`"


def upload_image_to_git(
    image_file,
    project: str,
    target_subfolder: str,
) -> Tuple[bool, str]:
    """
    Enregistre un fichier image PNG dans le repo local puis effectue
    add + commit + push vers le remote Git.

    Destination : LOCAL_REPO_PATH / project / IMAGES_DIR / target_subfolder / image.png

    Args:
        image_file:       Objet fichier-like avec attributs .name et .read()
                          (compatible st.file_uploader de Streamlit).
        project:          Nom du projet (ex: "PGETAB") ou "." pour la racine.
        target_subfolder: Chemin relatif du sous-dossier cible depuis images/
                          (ex: "Module_Eleves/SM_Inscription" ou "." pour la racine).

    Returns:
        (success: bool, message: str)
    """
    if not LOCAL_REPO_PATH.exists():
        return False, "❌ Dépôt non cloné. Rafraîchissez la page."

    if not project or project == ".":
        return False, "❌ Sélectionnez un projet spécifique avant d'uploader."

    # ── Validation du nom de fichier ─────────────────────────────────────────
    original_name = Path(image_file.name).name  # Securise contre les traversees
    if not original_name.lower().endswith(".png"):
        return False, "❌ Seuls les fichiers `.png` sont acceptés."

    # Nettoyage du nom : remplace les caracteres non surs
    safe_name = re.sub(r'[^\w\-_\.]', '_', original_name)

    # ── Construction du chemin de destination ────────────────────────────────
    images_root = _get_images_root(project)

    if target_subfolder in (".", "", None):
        dest_dir = images_root
    else:
        dest_dir = images_root / target_subfolder

    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / safe_name

    try:
        # ── Ecriture du fichier ──────────────────────────────────────────────
        dest_path.write_bytes(image_file.read())
        logger.info(f"Image enregistree : {dest_path}")

        # ── Git add + commit + push ──────────────────────────────────────────
        repo = Repo(LOCAL_REPO_PATH)

        rel_image = dest_path.relative_to(LOCAL_REPO_PATH).as_posix()
        repo.index.add([rel_image])

        if not repo.index.diff("HEAD") and not repo.untracked_files:
            return True, f"ℹ️ `{safe_name}` déjà à jour dans le dépôt (aucun changement)."

        proj_label  = project if project != "." else "racine"
        subfolder_label = target_subfolder if target_subfolder not in (".", "") else "images/"
        commit_msg  = (
            f"feat(images): ajout de {safe_name} "
            f"dans {subfolder_label} [{proj_label}] via Assist-Scripting"
        )
        repo.index.commit(commit_msg)

        push_info = repo.remotes.origin.push()
        for info in push_info:
            if info.flags & info.ERROR:
                return False, f"❌ Erreur push : {info.summary}"

        display_path = rel_image
        return True, f"✅ `{safe_name}` uploadé avec succès → `{display_path}`"

    except GitCommandError as e:
        return False, f"❌ Erreur Git : `{e.stderr.strip()}`"
    except Exception as e:
        return False, f"❌ Erreur inattendue : `{str(e)}`"


# ══════════════════════════════════════════════════════════════════════════════
#  PUSH VERS GIT
# ══════════════════════════════════════════════════════════════════════════════

def push_robot_file(
    robot_script: str,
    filename: str,
    commit_message: str = "feat(tests): ajout d'un nouveau cas de test via Assist-Scripting",
    project: str = None,
) -> Tuple[bool, str]:
    """
    Ecrit le .robot dans {project}/scripts/ et pousse vers le remote.
    Le parametre project est obligatoire — erreur si absent.
    """
    if not LOCAL_REPO_PATH.exists():
        return False, "❌ Depot non clone. Rafraichissez la page."

    if not project or project == ".":
        return False, "❌ Sélectionnez un projet spécifique avant de pousser (pas \"Tous les projets\")."

    if not filename.endswith(".robot"):
        filename += ".robot"
    filename = re.sub(r'[^\w\-_\. ]', '_', filename).replace(" ", "_")

    try:                                          # ← AJOUT
        with REPO_LOCK:                           # ← AJOUT

            try:
                repo       = Repo(LOCAL_REPO_PATH)
                tests_path = _ensure_tests_dir(repo, project=project)
                file_path  = tests_path / filename

                file_path.write_text(robot_script, encoding="utf-8")  # ← maintenant protégé

                relative_path = f"{project}/{TESTS_DIR}/{filename}"
                repo.index.add([relative_path])

                if not repo.index.diff("HEAD") and not repo.untracked_files:
                    return True, "ℹ️ Aucun changement detecte — fichier deja a jour."

                repo.index.commit(commit_message)
                push_info = repo.remotes.origin.push()

                for info in push_info:
                    if info.flags & info.ERROR:
                        return False, f"❌ Erreur push : {info.summary}"

                return True, f"✅ `{filename}` poussé avec succès dans `/{project}/scripts/`"

            except GitCommandError as e:
                return False, f"❌ Erreur Git : `{e.stderr.strip()}`"
            except Exception as e:
                return False, f"❌ Erreur inattendue : `{str(e)}`"

    except Timeout:                               # ← AJOUT
        return False, "⏳ Une autre opération Git est en cours — réessayez dans quelques secondes."


# ══════════════════════════════════════════════════════════════════════════════
#  UTILITAIRES
# ══════════════════════════════════════════════════════════════════════════════

def get_resource_files(project: str = None) -> List[str]:
    """Retourne les noms de modules .resource pour un projet donne (ou tous)."""
    return list(scan_all_keywords(project=project).keys())


def get_repo_status() -> Dict:
    if not LOCAL_REPO_PATH.exists():
        return {"cloned": False}
    try:
        repo     = Repo(LOCAL_REPO_PATH)
        projects = get_projects()
        return {
            "cloned":          True,
            "branch":          repo.active_branch.name,
            "last_commit":     repo.head.commit.message.strip()[:80],
            "last_commit_sha": repo.head.commit.hexsha[:7],
            "projects":        projects,
        }
    except Exception as e:
        return {"cloned": True, "error": str(e)}

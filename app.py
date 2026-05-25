"""
app.py
------
Interface Streamlit — Assist-Scripting v2
Objectif 1 : Authentification SHA-256
Objectif 2 : Template Robot Framework standardise (Gherkin)
Objectif 3 : Bibliothèque images avec navigation, creation de dossiers, upload cible
"""

import os
import bcrypt
import hashlib  
from pathlib import Path

import streamlit as st
import ai_engine

import logging
logging.basicConfig(level=logging.DEBUG)
logging.getLogger("ai_engine").setLevel(logging.DEBUG)

from git_logic import (
    clone_or_pull_repo,
    scan_all_keywords,
    scan_images,
    validate_images_in_script,
    push_robot_file,
    get_repo_status,
    get_projects,
    list_image_folders,
    create_new_directory,
    upload_image_to_git,
    parse_image_args_from_resources,
    LOCAL_REPO_PATH,
    IMAGES_DIR,
)
from ai_engine import (
    map_steps_to_keywords,
    generate_robot_script,
    analyze_mapping_quality,
    check_ai_available,
    AI_LABEL,
)

st.set_page_config(
    page_title=f"Assist-Scripting — {AI_LABEL}",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded",
)

CSS = """
<style>
  :root {
    --bg-main:#0f1117;--bg-card:#1a1d27;--bg-card2:#22263a;
    --accent:#4f8ef7;--accent2:#7c5af7;--green:#2ecc71;
    --orange:#f39c12;--red:#e74c3c;--text:#e8eaf0;
    --muted:#8b90a4;--border:#2e3350;
  }
  .stApp{background:var(--bg-main);color:var(--text);}
  .block-container{padding-top:1.5rem!important;max-width:1300px;}
  .rb-title{font-family:'JetBrains Mono',monospace;font-size:2rem;font-weight:700;
    background:linear-gradient(135deg,var(--accent),var(--accent2));
    -webkit-background-clip:text;-webkit-text-fill-color:transparent;margin-bottom:0.2rem;}
  .rb-subtitle{color:var(--muted);font-size:0.9rem;margin-bottom:1.5rem;}
  .rb-card{background:var(--bg-card);border:1px solid var(--border);border-radius:12px;padding:1.2rem 1.4rem;margin-bottom:1rem;}
  .rb-card-title{font-size:0.75rem;font-weight:600;text-transform:uppercase;letter-spacing:0.1em;color:var(--muted);margin-bottom:0.8rem;}
  .step-badge{display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:50%;
    background:linear-gradient(135deg,var(--accent),var(--accent2));color:#fff;font-size:0.75rem;font-weight:700;margin-right:0.5rem;vertical-align:middle;}
  .map-row{display:flex;align-items:flex-start;gap:0.8rem;padding:0.6rem 0.8rem;border-radius:8px;margin-bottom:0.4rem;
    background:var(--bg-card2);border-left:3px solid transparent;}
  .map-row.high{border-left-color:var(--green);}.map-row.medium{border-left-color:var(--orange);}
  .map-row.low{border-left-color:var(--red);}.map-row.nomatch{border-left-color:var(--red);background:rgba(231,76,60,0.08);}
  .map-original{color:var(--muted);font-size:0.8rem;flex:1;}.map-arrow{color:var(--accent);font-size:0.9rem;flex-shrink:0;}
  .map-keyword{font-family:monospace;font-size:0.82rem;color:var(--accent);flex:1;}
  .map-args{font-family:monospace;font-size:0.75rem;color:var(--accent2);}
  .map-badge{font-size:0.65rem;font-weight:700;padding:2px 6px;border-radius:4px;flex-shrink:0;}
  .badge-high{background:rgba(46,204,113,0.15);color:var(--green);}.badge-medium{background:rgba(243,156,18,0.15);color:var(--orange);}
  .badge-low{background:rgba(231,76,60,0.15);color:var(--red);}.badge-nomatch{background:rgba(231,76,60,0.2);color:var(--red);}
  .score-bar-bg{background:var(--bg-card2);border-radius:6px;height:8px;overflow:hidden;margin:0.4rem 0;}
  .score-bar-fill{height:100%;border-radius:6px;transition:width 0.5s ease;}
  .robot-code{font-family:'JetBrains Mono',monospace;font-size:0.8rem;line-height:1.6;
    background:#0a0c12;border:1px solid var(--border);border-radius:10px;padding:1.2rem;overflow-x:auto;white-space:pre;color:#c9d1e0;}
  .pill{display:inline-block;padding:3px 10px;border-radius:20px;font-size:0.72rem;font-weight:600;}
  .pill-green{background:rgba(46,204,113,0.15);color:var(--green);}.pill-red{background:rgba(231,76,60,0.15);color:var(--red);}
  .pill-orange{background:rgba(243,156,18,0.15);color:var(--orange);}.pill-blue{background:rgba(79,142,247,0.15);color:var(--accent);}
  section[data-testid="stSidebar"]{background:var(--bg-card);border-right:1px solid var(--border);}
  .stButton>button{background:linear-gradient(135deg,var(--accent),var(--accent2))!important;
    color:#fff!important;border:none!important;border-radius:8px!important;font-weight:600!important;}
  .stTextArea textarea,.stTextInput input{background:var(--bg-card2)!important;color:var(--text)!important;
    border:1px solid var(--border)!important;border-radius:8px!important;}
  [data-testid="stMetric"]{background:var(--bg-card);border:1px solid var(--border);border-radius:10px;padding:0.8rem!important;}
  hr{border-color:var(--border)!important;}
  .login-wrap{max-width:420px;margin:5rem auto;padding:2.5rem;background:var(--bg-card);
    border:1px solid var(--border);border-radius:16px;}
  .login-title{font-family:'JetBrains Mono',monospace;font-size:1.6rem;font-weight:700;
    background:linear-gradient(135deg,var(--accent),var(--accent2));
    -webkit-background-clip:text;-webkit-text-fill-color:transparent;text-align:center;margin-bottom:0.3rem;margin-top: 2rem;}
  .login-sub{color:var(--muted);font-size:0.85rem;text-align:center;margin-bottom:1.5rem;}
  /* Galerie images */
  .img-caption{font-size:0.7rem;color:var(--muted);text-align:center;margin-top:0.3rem;word-break:break-all;line-height:1.3;}
  .img-name{font-weight:600;color:var(--text);font-size:0.75rem;}
  .folder-chip{display:inline-block;background:var(--bg-card2);border:1px solid var(--border);
    border-radius:6px;padding:2px 8px;font-size:0.7rem;color:var(--accent);font-family:monospace;margin-right:4px;}
  .rb-title_v2{font-family:'JetBrains Mono',monospace;font-size:2rem;font-weight:700;
    background:linear-gradient(135deg,var(--accent),var(--accent2));
    -webkit-background-clip:text;-webkit-text-fill-color:transparent;margin-bottom:0.2rem;
    margin-top: 2rem;}
    .rb-card-title_v2{font-size:1.0rem;font-weight:600;text-transform:uppercase;letter-spacing:0.1em;color:var(--muted);margin-bottom:0.8rem;}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


# ══════════════════════════════════════════════════════════════════════════════
#  AUTHENTIFICATION BCRYPT
# ══════════════════════════════════════════════════════════════════════════════
def _check_password(plain: str, hashed: str) -> bool:          # ← REMPLACE _sha256
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def show_login_page():
    _, col, _ = st.columns([1.5, 2, 1.5])
    with col:
        st.markdown(
            '<p class="login-title">🤖 Assist-Scripting</p>'
            '<p class="login-sub">Identifiez-vous pour accéder à l\'assistant</p>',
            unsafe_allow_html=True,
        )
        st.markdown('<div style="margin-top: 50px;">', unsafe_allow_html=True)
        with st.form("login_form"):
            username = st.text_input("Identifiant", placeholder="identifiant")
            password = st.text_input("Mot de passe", type="password", placeholder="mot de passe")
            submit   = st.form_submit_button("Se connecter", use_container_width=True)
        st.markdown('</div>', unsafe_allow_html=True)
        if submit:
            exp_user = os.environ.get("AUTH_USER_HASH", "").strip()
            exp_pass = os.environ.get("AUTH_PASS_HASH", "").strip()
            if not exp_user or not exp_pass:
                st.error("❌ Variables AUTH_USER_HASH / AUTH_PASS_HASH manquantes dans le .env")
            elif _check_password(username, exp_user) and _check_password(password, exp_pass):
                st.session_state.authenticated = True
                st.rerun()
            else:
                st.error("❌ Identifiant ou mot de passe incorrect.")
    st.stop()


# ══════════════════════════════════════════════════════════════════════════════
#  SESSION STATE
# ══════════════════════════════════════════════════════════════════════════════

def init_session():
    defaults = {
        "authenticated":      False,
        "repo_ready":         False,
        "repo_message":       "",
        "keywords_by_module": {},
        "available_images":   [],
        "mapping_result":     None,
        "robot_script":       "",
        "selected_project":   None,
        "projects":           [],
        "show_gallery":       False,
        "img_upload_key":     0,
        "kw_image_args":      {},
        "_imgs_ok":      [],
        "_imgs_missing": [],
        "_imgs_hash":    None,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


init_session()

if not st.session_state.authenticated:
    show_login_page()


# ══════════════════════════════════════════════════════════════════════════════
#  SIDEBAR
# ══════════════════════════════════════════════════════════════════════════════

def render_sidebar():
    with st.sidebar:
        st.markdown(
                    f"""
                    <div style="margin-top: -50px; margin-bottom: 8px;">
                        <h3 style="margin-bottom: 2px;">🤖 Assist-Scripting</h3>
                        <p style="margin-top: 0; font-size: 0.8em; color: gray;">
                            <em>Moteur : <strong>{AI_LABEL}</strong></em>
                        </p>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
        st.markdown("---")

        git_url   = os.environ.get("GIT_REPO_URL", "")
        git_token = os.environ.get("GIT_TOKEN", "")
        ok_ai, _ = check_ai_available()

        git_pill = (
            '<span class="pill pill-green">✓ Configuré</span>'
            if git_url and git_token
            else '<span class="pill pill-red">✗ Manquant</span>'
        )
        ai_pill = (
            '<span class="pill pill-green">✓ Opérationnel</span>'
            if ok_ai
            else '<span class="pill pill-red">✗ Inaccessible</span>'
        )

        st.markdown(
                    f"""
                    <div style="font-size: 0.75em;">
                        <strong>Configuration</strong>
                        <div style="margin-top: 6px; margin-bottom: 6px;">
                            <span>Git &nbsp;</span>{git_pill}
                        </div>
                        <div style="margin-bottom: 10px;">
                            <span>IA &nbsp;&nbsp;</span>{ai_pill}
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

        st.markdown("---")
        if st.button("Initialiser / Rafraîchir", use_container_width=True):
            with st.spinner("Connexion au dépôt Git..."):
                repo, msg = clone_or_pull_repo()
                st.session_state.repo_message = msg
                if repo:
                    st.session_state.repo_ready        = True
                    st.session_state.projects          = get_projects()
                    st.session_state.selected_project  = None
                    st.session_state.keywords_by_module = scan_all_keywords()
                    st.session_state.available_images  = scan_images()
                    st.session_state.kw_image_args      = parse_image_args_from_resources()
                    st.session_state._imgs_hash     = None
                    for p in st.session_state.projects:
                        ai_engine.load_project_resources(project=p)
                    st.session_state.show_gallery      = False
                else:
                    st.session_state.repo_ready = False

        # ── Sélecteur de projet ───────────────────────────────────────────
        if st.session_state.repo_ready and st.session_state.projects:
            named_projects  = [p for p in st.session_state.projects if p != "."]
            project_options = ["— Tous les projets —"] + named_projects
            current_idx = 0
            if st.session_state.selected_project in st.session_state.projects:
                current_idx = named_projects.index(st.session_state.selected_project) + 1

            chosen = st.selectbox(
                "📁 Projet",
                options=project_options,
                index=current_idx,
                key="project_selector",
            )
            new_project = None if chosen == "— Tous les projets —" else chosen
            if new_project != st.session_state.selected_project:
                st.session_state.selected_project   = new_project
                st.session_state.keywords_by_module = scan_all_keywords(project=new_project)
                st.session_state.available_images   = scan_images(project=new_project)
                st.session_state.kw_image_args      = parse_image_args_from_resources(project=new_project)
                ai_engine.load_project_resources(project=new_project)
                st.session_state.mapping_result     = None
                st.session_state.robot_script       = ""
                st.session_state._imgs_hash         = None
                st.session_state.show_gallery       = False
                st.rerun()

        if st.session_state.repo_message:
            if "✅" in st.session_state.repo_message:
                st.success(st.session_state.repo_message)
            else:
                st.error(st.session_state.repo_message)

        if st.session_state.repo_ready:
            st.markdown("---")
            st.markdown("**Dépôt**")
            status = get_repo_status()
            st.markdown(f"🌿 `{status.get('branch', '?')}`")
            st.markdown(f"📦 commit `{status.get('last_commit_sha', '?')}`")
            if st.session_state.projects:
                st.markdown(f"📁 **{len(st.session_state.projects)}** projet(s)")
            st.markdown(
                f"🔑 **{len(st.session_state.keywords_by_module)}** module(s) · "
                f"{sum(len(v) for v in st.session_state.keywords_by_module.values())} kw"
            )
            st.markdown(f"🖼️ **{len(st.session_state.available_images)}** image(s)")
            if st.session_state.keywords_by_module:
                st.markdown("---")
                proj_label = st.session_state.selected_project or "Tous"
                st.markdown(f"**Modules — {proj_label}**")
                for mod, kws in st.session_state.keywords_by_module.items():
                    st.markdown(f"• `{mod}` ({len(kws)} kw)")

        st.markdown("---")
        if st.button("Déconnexion", use_container_width=True):
            st.session_state.clear()
            init_session()
            st.rerun()


# ══════════════════════════════════════════════════════════════════════════════
#  HELPERS UI PARTAGÉS
# ══════════════════════════════════════════════════════════════════════════════

def render_mapping_table(mapping_result: dict):
    for step in mapping_result.get("steps", []):
        matched    = step.get("matched", False)
        original   = step.get("original", "")
        keyword    = step.get("keyword", "")
        args       = step.get("args", [])
        confidence = step.get("confidence", "HIGH")
        suggestion = step.get("suggestion")

        if not matched:
            row_cls = badge_cls = "nomatch"
            badge_txt = "NON MAPPÉ"
        else:
            row_cls   = confidence.lower()
            badge_cls = f"badge-{confidence.lower()}"
            badge_txt = confidence

        args_html = f'<span class="map-args">{" | ".join(args)}</span>' if args else ""
        kw_html = (
            f'<span class="map-keyword">{keyword}</span>'
            if matched
            else (
                '<span style="color:#e74c3c;font-size:0.8rem;">Aucun keyword trouvé'
                + (f' — suggestion : <em>{suggestion}</em>' if suggestion else "")
                + "</span>"
            )
        )
        st.markdown(
            f'<div class="map-row {row_cls}">'
            f'<span class="map-original">{original}</span>'
            f'<span class="map-arrow">→</span>'
            f'<span style="flex:2">{kw_html} {args_html}</span>'
            f'<span class="map-badge {badge_cls}">{badge_txt}</span>'
            f'</div>',
            unsafe_allow_html=True,
        )


def render_quality_score(quality: dict):
    score = quality["quality_score"]
    color = "#2ecc71" if score >= 80 else ("#f39c12" if score >= 50 else "#e74c3c")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total étapes",  quality["total"])
    c2.metric("Mappées ✓",     quality["matched"])
    c3.metric("Non mappées ✗", quality["unmatched"])
    c4.metric("Score qualité", f"{score}%")
    st.markdown(
        f'<div class="score-bar-bg">'
        f'<div class="score-bar-fill" style="width:{score}%;background:{color};"></div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def _escape_robot(text: str) -> str:
    """Échappe le script Robot pour affichage HTML safe."""
    return (
        text
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("#", "&#35;")
        .replace("{", "&#123;")
        .replace("}", "&#125;")
        .replace("$", "&#36;")
    )


def _project_is_selected() -> bool:
    """Retourne True si un projet spécifique (non nul) est sélectionné."""
    p = st.session_state.selected_project
    return bool(p and p not in (".", "— Tous les projets —"))


# ══════════════════════════════════════════════════════════════════════════════
#  ONGLET : 🖼️ BIBLIOTHÈQUE IMAGES
# ══════════════════════════════════════════════════════════════════════════════

def render_tab_images():
    project      = st.session_state.selected_project
    lib_enabled  = _project_is_selected()

    # Initialisation des clés de reset et messages de statut
    if "folder_create_key" not in st.session_state:
        st.session_state.folder_create_key = 0
    if "img_upload_key" not in st.session_state:
        st.session_state.img_upload_key = 0
    if "folder_status" not in st.session_state:
        st.session_state.folder_status = None   # (ok: bool, msg: str)
    if "upload_status" not in st.session_state:
        st.session_state.upload_status = None   # (ok: bool, msg: str)

    st.markdown('<p class="rb-title" style="font-size:1.4rem;">🖼️ Bibliothèque Images</p>', unsafe_allow_html=True)

    if not lib_enabled:
        st.info("Sélectionnez un projet spécifique dans la barre latérale pour gérer les images.")
        return

    # ── Navigation : sélection du dossier cible ──────────────────────────────
    st.markdown('<div class="rb-card">', unsafe_allow_html=True)
    st.markdown('<p class="rb-card-title_v2">📁 Navigation — Dossier cible</p>', unsafe_allow_html=True)

    folders = list_image_folders(project)

    if not folders:
        st.warning(
            f"⚠️ Le dossier `{project}/images/` n'existe pas encore dans le dépôt. "
            "Créez un premier sous-dossier ci-dessous pour l'initialiser."
        )
        folders = ["."]

    def _folder_label(f: str) -> str:
        return "/ (racine images/)" if f == "." else f

    folder_labels  = [_folder_label(f) for f in folders]
    folder_map     = {_folder_label(f): f for f in folders}

    selected_label = st.selectbox(
        "📁 Choisir Dossier cible",
        options=folder_labels,
        key="img_target_folder_label",
    )
    selected_folder = folder_map[selected_label]

    display_path = (
        f"{project}/images/"
        if selected_folder == "."
        else f"{project}/images/{selected_folder}/"
    )
    st.caption(f"Chemin complet : `{display_path}`")

    st.markdown('</div>', unsafe_allow_html=True)

    # ── Organisation : créer un sous-dossier ─────────────────────────────────
    st.markdown('<div class="rb-card">', unsafe_allow_html=True)
    st.markdown('<p class="rb-card-title_v2">➕ Créer un nouveau dossier</p>', unsafe_allow_html=True)

    # Affichage statut création : toast temporaire si succès, barre rouge si erreur
    if st.session_state.folder_status is not None:
        ok_f, msg_f = st.session_state.folder_status
        if ok_f:
            st.toast(f"{msg_f}")
            st.session_state.folder_status = None
        else:
            st.error(f"{msg_f}")

    col_name, col_btn = st.columns([4, 1])
    with col_name:
        new_folder_name = st.text_input(
            "Nom du dossier",
            placeholder="Ex : SM_Reinscription",
            key=f"new_folder_input_{st.session_state.folder_create_key}",
            label_visibility="collapsed",
        )
    with col_btn:
        create_btn = st.button("Créer un dossier", use_container_width=True, key="btn_create_folder")

    st.caption(
        f"Sera créé dans : `{display_path}{new_folder_name}/`"
        if new_folder_name.strip()
        else f"Sera créé dans : `{display_path}<nom>/`"
    )

    if create_btn:
        if not new_folder_name.strip():
            st.error("❌ Saisissez un nom de dossier.")
        else:
            with st.spinner("Création et push en cours..."):
                ok, msg = create_new_directory(project, selected_folder, new_folder_name.strip())
            st.session_state.folder_status = (ok, msg)
            if ok:
                st.session_state.folder_create_key += 1
            st.rerun()

    st.markdown('</div>', unsafe_allow_html=True)

    # ── Upload : envoyer une image PNG ────────────────────────────────────────
    st.markdown('<div class="rb-card">', unsafe_allow_html=True)
    st.markdown('<p class="rb-card-title_v2">⬆️ Upload d\'image PNG</p>', unsafe_allow_html=True)

    # Affichage statut upload : toast temporaire si succès, barre rouge si erreur
    if st.session_state.upload_status is not None:
        ok_u, msg_u = st.session_state.upload_status
        if ok_u:
            st.toast(f"{msg_u}")
            st.session_state.upload_status = None
        else:
            st.error(f"{msg_u}")

    uploaded_file = st.file_uploader(
        f"Déposer une image `.png` → `{display_path}`",
        type=["png"],
        key=f"img_uploader_{st.session_state.img_upload_key}",
        label_visibility="visible",
    )

    if uploaded_file is not None:
        col_prev, col_act = st.columns([1, 2])
        with col_prev:
            st.image(uploaded_file, caption=uploaded_file.name, use_column_width=True)
        with col_act:
            st.markdown(f"**Fichier :** `{uploaded_file.name}`")
            st.markdown(f"**Taille :** {uploaded_file.size / 1024:.1f} Ko")
            st.markdown(f"**Destination :** `{display_path}{uploaded_file.name}`")

            upload_btn = st.button("Envoyer vers Git", use_container_width=True, key="btn_upload_img")
            if upload_btn:
                uploaded_file.seek(0)
                with st.spinner("Upload et push en cours..."):
                    ok, msg = upload_image_to_git(uploaded_file, project, selected_folder)
                st.session_state.upload_status = (ok, msg)
                if ok:
                    st.session_state.available_images = scan_images(project=project)
                    st.session_state.img_upload_key += 1
                st.rerun()

    st.markdown('</div>', unsafe_allow_html=True)

    # ── Galerie à la demande ──────────────────────────────────────────────────
    st.markdown('<div class="rb-card">', unsafe_allow_html=True)
    st.markdown('<p class="rb-card-title_v2">🖼️ Galerie du projet</p>', unsafe_allow_html=True)

    if not st.session_state.show_gallery:
        total_imgs = len(st.session_state.available_images)
        st.caption(f"{total_imgs} image(s) disponible(s) dans le projet (tous dossiers).")
        if st.button("Afficher la galerie", key="btn_show_gallery"):
            st.session_state.show_gallery = True
            st.rerun()
    else:
        if st.button("Masquer la galerie", key="btn_hide_gallery"):
            st.session_state.show_gallery = False
            st.rerun()

        extensions = {".png", ".jpg", ".jpeg", ".bmp", ".gif"}
        proj_images_root = (
            LOCAL_REPO_PATH / project / IMAGES_DIR
            if project != "."
            else LOCAL_REPO_PATH / IMAGES_DIR
        )

        image_entries = []
        if proj_images_root.exists():
            for f in sorted(proj_images_root.rglob("*")):
                if f.is_file() and f.suffix.lower() in extensions:
                    rel = f.relative_to(proj_images_root).as_posix()
                    image_entries.append((rel, f))

        if not image_entries:
            st.info("Aucune image trouvée dans ce projet.")
        else:
            st.caption(f"**{len(image_entries)}** image(s) — affichage en grille 4 colonnes")
            cols = st.columns(4)
            for idx, (rel_path, abs_path) in enumerate(image_entries):
                col = cols[idx % 4]
                with col:
                    try:
                        st.image(str(abs_path), use_column_width=True)
                    except Exception:
                        st.markdown("⚠️ *Aperçu indisponible*")
                    img_name = Path(rel_path).name
                    folder   = str(Path(rel_path).parent) if Path(rel_path).parent != Path(".") else "/"
                    st.markdown(
                        f'<div class="img-caption">'
                        f'<span class="img-name">{img_name}</span><br>'
                        f'<span class="folder-chip">{folder}</span>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )

    st.markdown('</div>', unsafe_allow_html=True)


# ══════════════════════════════════════════════════════════════════════════════
#  ONGLET : 📝 GÉNÉRER UN SCRIPT
# ══════════════════════════════════════════════════════════════════════════════

def render_tab_script():
    st.markdown('<p class="rb-title" style="font-size:1.4rem;">📝 Générer un script Robot Framework</p>', unsafe_allow_html=True)

    keywords_by_module = st.session_state.keywords_by_module
    available_images   = st.session_state.available_images

    # ── ÉTAPE 1 : Saisie ─────────────────────────────────────────────────────
    st.markdown('<div class="rb-card">', unsafe_allow_html=True)
    st.markdown(
        '<p class="rb-card-title"><span class="step-badge">1</span> Saisie du cas de test</p>',
        unsafe_allow_html=True,
    )

    col_left, col_right = st.columns([3, 2])
    with col_left:
        user_text = st.text_area(
            "Décrivez vos étapes (Gherkin, SquashTM ou texte libre) :",
            height=180,
            placeholder=(
                "Given lance pgetab\n"
                "When saisis \"admin\" sur l'image \"champ_user\"\n"
                "Then verification  icone_accueil "
            ),
            key="user_test_input",
        )
        doc_text = st.text_input(
            "Documentation du test :",
            placeholder="Ex : Vérifie que l'utilisateur peut se connecter à pgetab.",
            key="doc_input",
        )

    with col_right:
        st.markdown("**Modules .resource**")
        if keywords_by_module:
            selected_modules = st.multiselect(
                "Modules à importer :",
                options=list(keywords_by_module.keys()),
                default=list(keywords_by_module.keys()),
                key="selected_modules",
            )
        else:
            st.error("Aucun module dans /resources/")
            selected_modules = []

    st.markdown('</div>', unsafe_allow_html=True)

    # ── ÉTAPE 2 : Mapping IA ─────────────────────────────────────────────────
    st.markdown('<div class="rb-card">', unsafe_allow_html=True)
    st.markdown(
        f'<p class="rb-card-title"><span class="step-badge">2</span> Mapping IA → Keywords '
        f'<span style="color:var(--muted);font-size:0.7rem;">({AI_LABEL})</span></p>',
        unsafe_allow_html=True,
    )

    col_btn, col_info = st.columns([2, 5])
    with col_btn:
        map_btn = st.button("🧠 Mapper avec l'IA", use_container_width=True)
    with col_info:
        if selected_modules:
            total_kw = sum(len(keywords_by_module.get(m, [])) for m in selected_modules)
            st.caption(f"🔑 {total_kw} keywords dans {len(selected_modules)} module(s)")

    if map_btn:
        if not user_text.strip():
            st.error("❌ Saisissez des étapes de test.")
        elif not selected_modules:
            st.error("❌ Sélectionnez au moins un module .resource.")
        else:
            ok_ai, msg_ai = check_ai_available()
            if not ok_ai:
                st.error(msg_ai)
            else:
                with st.spinner(f"🧠 Analyse via {AI_LABEL}..."):
                    result, error = map_steps_to_keywords(
                        user_text,
                        selected_resource_names=selected_modules,
                    )
                if error:
                    st.error(error)
                else:
                    st.session_state.mapping_result = result
                    st.session_state.robot_script   = generate_robot_script(
                        result,
                        selected_resource_names=selected_modules,
                        documentation=doc_text,
                    )

    if st.session_state.mapping_result:
        result  = st.session_state.mapping_result
        quality = analyze_mapping_quality(result)
        st.markdown("---")
        st.markdown(f"**Résultat : _{result.get('test_name', '')}_**")
        render_quality_score(quality)
        if quality["unmatched"] > 0:
            st.error(
                f"⛔ **{quality['unmatched']} étape(s) non mappée(s)** — "
                "Vérifiez vos fichiers .resource ou reformulez les étapes."
            )
            for step in quality["unmatched_steps"]:
                st.markdown(f"  - `{step}`")
        st.markdown("**Détail du mapping :**")
        render_mapping_table(result)

    st.markdown('</div>', unsafe_allow_html=True)

    # ── ÉTAPE 3 : Script généré ───────────────────────────────────────────────
    if st.session_state.robot_script:
        st.markdown('<div class="rb-card">', unsafe_allow_html=True)
        st.markdown(
            '<p class="rb-card-title"><span class="step-badge">3</span> Script .robot généré</p>',
            unsafe_allow_html=True,
        )

        st.markdown(
            '<div class="robot-code">' + _escape_robot(st.session_state.robot_script) + '</div>',
            unsafe_allow_html=True,
        )

        with st.expander("✏️ Éditer manuellement"):
            edited = st.text_area(
                "Script :", value=st.session_state.robot_script, height=350, key="edited_script"
            )
            if st.button("💾 Appliquer"):
                st.session_state.robot_script = edited
                st.success("✅ Script mis à jour.")
                st.rerun()

        st.markdown('</div>', unsafe_allow_html=True)

        # ── ÉTAPE 4 : Validation images ──────────────────────────────────────
        st.markdown('<div class="rb-card">', unsafe_allow_html=True)
        st.markdown(
            '<p class="rb-card-title"><span class="step-badge">4</span> Validation images Sikuli</p>',
            unsafe_allow_html=True,
        )

        # validate_images_in_script utilise rglob en interne → recherche récursive
        script_hash = hashlib.md5(st.session_state.robot_script.encode()).hexdigest()
        if st.session_state.get("_imgs_hash") != script_hash:
            imgs_ok, imgs_missing = validate_images_in_script(
                st.session_state.robot_script,
                project=st.session_state.selected_project,
                kw_image_args=st.session_state.kw_image_args,
            )
            st.session_state._imgs_ok      = imgs_ok
            st.session_state._imgs_missing = imgs_missing
            st.session_state._imgs_hash    = script_hash
        imgs_ok      = st.session_state._imgs_ok
        imgs_missing = st.session_state._imgs_missing

        if not imgs_ok and not imgs_missing:
            st.info("ℹ️ Aucune image Sikuli référencée dans ce script.")
        else:
            if imgs_ok:
                st.success(
                    f"✅ {len(imgs_ok)} image(s) validée(s) : "
                    + ", ".join(f"`{i}`" for i in imgs_ok)
                )
            if imgs_missing:
                st.error(
                    f"⛔ **{len(imgs_missing)} image(s) introuvable(s)** :\n"
                    + "\n".join(f"  - `{img}`" for img in imgs_missing)
                )
                if available_images:
                    st.caption("Disponibles : " + ", ".join(f"`{i}`" for i in available_images))

        st.markdown('</div>', unsafe_allow_html=True)

        # ── ÉTAPE 5 : Push Git ───────────────────────────────────────────────
        quality       = analyze_mapping_quality(st.session_state.mapping_result) if st.session_state.mapping_result else {}
        has_unmatched = quality.get("unmatched", 0) > 0
        has_missing   = len(imgs_missing) > 0
        no_project    = not _project_is_selected()

        st.markdown('<div class="rb-card">', unsafe_allow_html=True)
        st.markdown(
            '<p class="rb-card-title"><span class="step-badge">5</span> Push vers Git</p>',
            unsafe_allow_html=True,
        )

        c1, c2 = st.columns([2, 3])
        with c1:
            result_data   = st.session_state.mapping_result or {}
            default_name  = (
                f"TC_{result_data.get('test_name', 'test').replace(' ', '_')[:40]}.robot"
                if st.session_state.mapping_result
                else "test.robot"
            )
            robot_filename = st.text_input("Nom du fichier :", value=default_name, key="robot_filename")
        with c2:
            commit_msg = st.text_input(
                "Message de commit :",
                value="feat(scripts): ajout d'un nouveau cas de test via Assist-Scripting",
                key="commit_msg",
            )

        if no_project:
            st.warning("⚠️ Sélectionnez un projet spécifique — Push bloqué.")
        if has_unmatched:
            st.warning("⚠️ Étapes non mappées — Push bloqué.")
        if has_missing:
            st.warning("⚠️ Images manquantes — Push bloqué.")

        c_push, c_dl = st.columns(2)
        with c_push:
            push_btn = st.button(
                "🚀 Pousser vers Git",
                use_container_width=True,
                disabled=(has_unmatched or has_missing or no_project),
                key="btn_push_robot",
            )
        with c_dl:
            st.download_button(
                "⬇️ Télécharger .robot",
                data=st.session_state.robot_script,
                file_name=robot_filename,
                mime="text/plain",
                use_container_width=True,
            )

        if push_btn and not (has_unmatched or has_missing or no_project):
            with st.spinner("Push en cours..."):
                success, push_msg = push_robot_file(
                    st.session_state.robot_script,
                    robot_filename,
                    commit_msg,
                    project=st.session_state.selected_project,
                )
            if success:
                st.success(push_msg)
            else:
                st.error(push_msg)

        st.markdown('</div>', unsafe_allow_html=True)


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════════════════════

def main():
    render_sidebar()

    st.markdown('<p class="rb-title_v2">🤖 Assist-Scripting</p>', unsafe_allow_html=True)
    st.markdown(
        '<p class="rb-subtitle">Transforme tes cas de test en scripts Robot Framework</p>',
        unsafe_allow_html=True,
    )

    if not st.session_state.repo_ready:
        st.info("Cliquez sur **Initialiser / Rafraîchir** dans la barre latérale.")
        missing = []
        if not os.environ.get("GIT_REPO_URL"):
            missing.append("`GIT_REPO_URL`")
        if not os.environ.get("GIT_TOKEN"):
            missing.append("`GIT_TOKEN`")
        ok_ai, msg_ai = check_ai_available()
        if not ok_ai:
            missing.append(f"IA ({msg_ai})")
        if missing:
            st.warning(f"⚠️ Problèmes de configuration : {', '.join(missing)}")
        return

    # ── Navigation par onglets ────────────────────────────────────────────────
    tab_script, tab_images = st.tabs(["Générer un script", "Bibliothèque Images"])

    with tab_script:
        render_tab_script()

    with tab_images:
        render_tab_images()


if __name__ == "__main__":
    main()

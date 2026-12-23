"""Charte de marque de bout en bout : logo, police, et leur usage au rendu.

La preuve que la police de la charte est RÉELLEMENT utilisée repose sur une
police absente du système : une copie de DejaVu Serif renommée « KoraTstSerif ».
- avec la police envoyée, le rendu doit être identique à DejaVu Serif (mêmes
  glyphes) ;
- sans elle, le moteur retombe sur une police de secours : pixels différents.
Une simple vérification « le nom est passé » ne prouverait rien : libass et
Chromium remplacent une police introuvable sans erreur.
"""
from __future__ import annotations

import io
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from app.identity import actifs
from app.identity.charters import delete_charte, save_charte
from app.identity.schema import Charte

DEJAVU_SERIF = Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf")
DEJAVU_SERIF_GRAS = Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf")
FAMILLE = "KoraTstSerif"          # même longueur que « DejaVu Serif »


def _renommer(brut: bytes) -> bytes:
    ancien, nouveau = "DejaVu Serif", FAMILLE
    assert len(ancien) == len(nouveau)
    brut = brut.replace(ancien.encode("utf-16-be"), nouveau.encode("utf-16-be"))
    return brut.replace(ancien.encode("mac_roman"), nouveau.encode("mac_roman"))


@pytest.fixture(scope="module")
def police_renommee() -> bytes:
    """DejaVu Serif renommée : même dessin, nom inconnu du système."""
    return _renommer(DEJAVU_SERIF.read_bytes())


def test_la_graisse_est_lue_dans_le_fichier() -> None:
    assert actifs.graisse(DEJAVU_SERIF.read_bytes()) == 400
    assert actifs.graisse(DEJAVU_SERIF_GRAS.read_bytes()) == 700


def test_avec_une_police_regular_rien_n_est_epaissi(charte: Charte,
                                                   police_renommee: bytes) -> None:
    """Sous-titres : le gras suit le fichier de la marque, jamais un faux gras."""
    from app.captions.schema import CaptionLook
    from app.captions.service import look_depuis_charte

    assert look_depuis_charte(charte.id, CaptionLook()).bold is True   # sans police
    fichier, famille = actifs.enregistrer_police(charte.id, police_renommee)
    save_charte(charte.model_copy(update={"font_file": fichier, "font": famille,
                                          "font_weight": 400}))
    look = look_depuis_charte(charte.id, CaptionLook())
    assert look.font == FAMILLE and look.bold is False


def test_la_police_de_test_est_bien_absente_du_systeme() -> None:
    """Sinon les tests de rendu ne prouveraient rien."""
    r = subprocess.run(["fc-list", f":family={FAMILLE}"], capture_output=True, text=True)
    assert r.stdout.strip() == ""


@pytest.fixture()
def charte() -> Charte:
    c = save_charte(Charte(name="Marque test", palette={
        "bg1": "#0B1B4D", "bg2": "#2F5BFF", "fg": "#F7F9FC", "accent": "#FFB020"}))
    yield c
    delete_charte(c.id)


# ========================================================= Police ===== #
def test_le_nom_de_famille_est_lu_dans_le_fichier(police_renommee: bytes) -> None:
    assert actifs.nom_de_famille(police_renommee) == FAMILLE
    assert actifs.nom_de_famille(DEJAVU_SERIF.read_bytes()) == "DejaVu Serif"


@pytest.mark.parametrize("contenu, motif", [
    (b"wOFF" + b"\0" * 64, "TTF ou OTF"),
    (b"wOF2" + b"\0" * 64, "TTF ou OTF"),
    (b"<svg></svg>" + b"\0" * 64, "TTF ou OTF"),
    (b"\x00\x01\x00\x00" + b"\xff" * 8, "illisible|sans table"),
])
def test_une_police_invalide_est_refusee(contenu: bytes, motif: str) -> None:
    with pytest.raises(actifs.ActifInvalide, match=motif):
        actifs.nom_de_famille(contenu)


def test_une_police_hors_de_son_dossier_n_est_jamais_lue(charte: Charte,
                                                          police_renommee: bytes) -> None:
    fichier, _ = actifs.enregistrer_police(charte.id, police_renommee)
    assert actifs.chemin_police(charte.model_copy(update={"font_file": fichier}))
    dossier = actifs.dossier(charte.id).resolve()
    for piege in ("../../../etc/passwd", "/etc/passwd", "police.txt",
                  "../../autre/police.ttf", "/etc/fonts/x.ttf"):
        lu = actifs.chemin_police(charte.model_copy(update={"font_file": piege}))
        # Seul le NOM de fichier compte : au pire, la police de cette charte.
        assert lu is None or lu.parent == dossier, f"{piege} → {lu}"


def test_un_identifiant_de_charte_piege_est_refuse() -> None:
    for piege in ("../x", "a/b", "", ".."):
        with pytest.raises(actifs.ActifInvalide):
            actifs.dossier(piege)


# =========================================================== Logo ===== #
def _png(w: int, h: int, *, marge: int = 0) -> bytes:
    image = Image.new("RGBA", (w + 2 * marge, h + 2 * marge), (0, 0, 0, 0))
    image.paste(Image.new("RGBA", (w, h), (47, 91, 255, 255)), (marge, marge))
    tampon = io.BytesIO()
    image.save(tampon, format="PNG")
    return tampon.getvalue()


def test_le_logo_est_rogne_et_reencode(charte: Charte) -> None:
    url = actifs.enregistrer_logo(charte.id, _png(200, 100, marge=150))
    assert url == f"/design/chartes/{charte.id}/logo.png"
    with Image.open(actifs.dossier(charte.id) / "logo.png") as image:
        assert image.format == "PNG"
        assert image.size == (200, 100), "Les marges transparentes devaient être rognées."


def test_un_logo_geant_est_reduit(charte: Charte) -> None:
    actifs.enregistrer_logo(charte.id, _png(4000, 1000))
    with Image.open(actifs.dossier(charte.id) / "logo.png") as image:
        assert max(image.size) == actifs.LOGO_MAX_COTE


@pytest.mark.parametrize("contenu", [b"pas une image", b"<svg xmlns='x'></svg>", b""])
def test_un_logo_illisible_est_refuse(charte: Charte, contenu: bytes) -> None:
    with pytest.raises(actifs.ActifInvalide):
        actifs.enregistrer_logo(charte.id, contenu)


def test_un_logo_entierement_transparent_est_refuse(charte: Charte) -> None:
    vide = io.BytesIO()
    Image.new("RGBA", (50, 50), (0, 0, 0, 0)).save(vide, format="PNG")
    with pytest.raises(actifs.ActifInvalide, match="transparent"):
        actifs.enregistrer_logo(charte.id, vide.getvalue())


# ========================================================= Routes ===== #
@pytest.fixture()
def client():
    from fastapi.testclient import TestClient

    from app.main import app
    return TestClient(app)


def test_parcours_complet_par_l_api(client, police_renommee: bytes) -> None:
    c = client.post("/api/identity/chartes", json={
        "name": "NexMove", "palette": {"bg1": "#0B1B4D", "fg": "#F7F9FC",
                                       "accent": "#FFB020"}}).json()

    r = client.post(f"/api/identity/chartes/{c['id']}/logo",
                    files={"file": ("logo.png", _png(120, 120), "image/png")})
    assert r.status_code == 200, r.text
    assert r.json()["logo_url"] == f"/design/chartes/{c['id']}/logo.png"

    r = client.post(f"/api/identity/chartes/{c['id']}/font",
                    files={"file": ("Marque.ttf", police_renommee, "font/ttf")})
    assert r.status_code == 200, r.text
    assert r.json()["font"] == FAMILLE, "Le nom doit venir du fichier, pas de la saisie."

    r = client.post(f"/api/identity/chartes/{c['id']}/font",
                    files={"file": ("x.woff2", b"wOF2" + b"\0" * 40, "font/woff2")})
    assert r.status_code == 422 and "TTF" in r.json()["detail"]

    dossier = actifs.dossier(c["id"])
    assert (dossier / "logo.png").is_file() and (dossier / "police.ttf").is_file()
    assert client.delete(f"/api/identity/chartes/{c['id']}").status_code == 200
    assert not dossier.exists(), "Les fichiers d'une charte supprimée doivent partir."


def test_un_envoi_vers_une_charte_inconnue_est_refuse(client) -> None:
    r = client.post("/api/identity/chartes/inconnue/logo",
                    files={"file": ("l.png", _png(10, 10), "image/png")})
    assert r.status_code == 404


def test_un_rendu_avec_une_charte_inconnue_est_refuse(client) -> None:
    """Ignorée, elle donnerait une vidéo aux couleurs de KORA sans prévenir."""
    r = client.post("/api/montage/render", json={
        "charte_id": "inexistante",
        "timeline": {"format": "9:16", "clips": [
            {"media_id": "x", "kind": "photo", "duration": 2.0}]}})
    assert r.status_code == 422
    assert "Charte introuvable" in r.json()["detail"]


# ======================================================== Thème ======= #
def test_les_couleurs_manquantes_derivent_de_la_charte(charte: Charte) -> None:
    from app.motion.render import theme_pour
    t = theme_pour(charte.id)
    assert t["bg"] == "#0B1B4D" and t["accent"] == "#FFB020"
    # Texte secondaire : entre le texte et le fond de la charte, pas le beige KORA.
    assert t["muted"] not in ("#A79E90",)
    r, g, b = (int(t["muted"][i:i + 2], 16) for i in (1, 3, 5))
    assert b > r, "Le texte secondaire doit tirer vers le bleu de la charte."


def test_une_couleur_mal_formee_est_ignoree() -> None:
    from app.motion.render import theme_pour
    c = save_charte(Charte(name="X", palette={"bg1": "#0B1B4D", "fg": "red",
                                              "accent": "#FFB02"}))
    try:
        t = theme_pour(c.id)
        assert "fg" not in t and "accent" not in t
    finally:
        delete_charte(c.id)


# ============================================ Rendu : libass ========== #
def _image(video: Path, dest: Path, t: float = 0.5) -> Image.Image:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(t), "-i", str(video),
                    "-frames:v", "1", str(dest)], check=True)
    return Image.open(dest).convert("L")


def _ecart(a: Image.Image, b: Image.Image) -> float:
    pa, pb = a.getdata(), b.getdata()
    return sum(abs(x - y) for x, y in zip(pa, pb)) / len(pa)


_ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: 480
PlayResY: 270

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: S,{police},54,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:02.00,S,,0,0,0,,Agfy Rg
"""


async def _incruster(tmp: Path, nom: str, police: str, fonts_dir: Path | None) -> Image.Image:
    from app.montage import ffmpeg_ops as ops
    travail = tmp / nom
    travail.mkdir()
    fond = travail / "fond.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "color=c=0x202020:s=480x270:r=24:d=2", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(fond)], check=True)
    doc = travail / "doc.ass"
    doc.write_text(_ASS.format(police=police), encoding="utf-8")
    sortie = travail / "sortie.mp4"
    await ops.burn_overlays(fond, sortie, height=270, ass_paths=[doc],
                            fonts_dir=fonts_dir)
    return _image(sortie, travail / "image.png")


@pytest.mark.media
async def test_libass_utilise_la_police_envoyee(tmp_path: Path, charte: Charte,
                                               police_renommee: bytes) -> None:
    actifs.enregistrer_police(charte.id, police_renommee)
    dossier = actifs.dossier(charte.id)

    avec = await _incruster(tmp_path, "avec", FAMILLE, dossier)
    reference = await _incruster(tmp_path, "reference", "DejaVu Serif", None)
    sans = await _incruster(tmp_path, "sans", FAMILLE, None)

    assert _ecart(avec, reference) < 0.5, "La police envoyée n'a pas été utilisée."
    assert _ecart(sans, reference) > 2.0, (
        "Témoin invalide : sans la police envoyée, le rendu devait différer.")


# =========================================== Rendu : Chromium ========= #
@pytest.mark.media
@pytest.mark.slow
async def test_l_habillage_utilise_la_police_envoyee(tmp_path: Path,
                                                    police_renommee: bytes) -> None:
    from app.motion import render as motion
    from app.motion.schema import MotionKind, MotionSpec

    # Les titres sont en gras : on envoie le fichier GRAS, comme le ferait une
    # marque ; la référence est la même police installée sur le système.
    grasse = _renommer(DEJAVU_SERIF_GRAS.read_bytes())
    palette = {"bg1": "#0B1B4D", "fg": "#F7F9FC", "accent": "#FFB020"}
    envoyee = save_charte(Charte(name="A", palette=palette))
    actifs.enregistrer_police(envoyee.id, grasse)
    envoyee = save_charte(envoyee.model_copy(update={
        "font": FAMILLE, "font_file": "police.ttf", "font_weight": actifs.graisse(grasse)}))
    # Référence : le VRAI fichier DejaVu Serif Bold, envoyé lui aussi. Les deux
    # rendus passent ainsi par le même chemin (police web) : dans l'image de
    # production, Chromium lisse autrement une police système et une police
    # web, et les comparer mesurerait ce lissage, pas la police (CI dccf8a7).
    systeme = save_charte(Charte(name="A", palette=palette))
    actifs.enregistrer_police(systeme.id, DEJAVU_SERIF_GRAS.read_bytes())
    systeme = save_charte(systeme.model_copy(update={
        "font": "DejaVu Serif", "font_file": "police.ttf", "font_weight": 700}))
    absente = save_charte(Charte(name="A", palette=palette, font=FAMILLE))
    spec = MotionSpec(kind=MotionKind.TITLE, title="Agfy Rg")

    images = {}
    try:
        for nom, c in (("envoyee", envoyee), ("systeme", systeme), ("absente", absente)):
            (tmp_path / nom).mkdir()
            chemin, _ = await motion.rendre(spec, charte_id=c.id, format="16:9",
                                            w=480, h=270, fps=15, duree=2.0,
                                            travail=tmp_path / nom)
            images[nom] = _image(chemin, tmp_path / f"{nom}.png", t=1.2)
    finally:
        for c in (envoyee, systeme, absente):
            delete_charte(c.id)

    # Critère RELATIF : un seuil absolu mesurerait le lissage de la machine.
    proche = _ecart(images["envoyee"], images["systeme"])
    temoin = _ecart(images["absente"], images["systeme"])
    ecarts = f"envoyée/référence {proche:.3f}, secours/référence {temoin:.3f}"
    assert temoin > 0.3, f"Témoin invalide, rendus indiscernables ({ecarts})."
    assert proche < 0.5 * temoin, (
        f"Chromium n'a pas utilisé la police envoyée avec la charte ({ecarts}).")

"""Rendu d'une Timeline en MP4.

Chaîne : normalisation de chaque plan → concaténation → post-production
(voix off, musique) → incrustation du filigrane → MP4 final.

Deux profils de rendu. La **prévisualisation** travaille en basse définition
pour revenir en quelques secondes : elle sert à juger l'ordre, le rythme et les
titres. Le **rendu final** est le livrable. Sans prévisualisation, chaque essai
coûte un rendu complet, ce qui décourage l'ajustement — c'est le premier frein
à la qualité du résultat.

Les plans normalisés sont mis en cache (voir `cache.py`) : d'un essai à
l'autre, seuls les plans réellement modifiés sont recalculés.

La décision de filigrane est prise ici, côté serveur, à partir du rôle déjà
authentifié par le routeur : un rôle gratuit ne peut pas l'éviter.
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time
from pathlib import Path

from ..media import storage as media_store
from ..media.schema import MediaKind
from ..render.assets import storage_root
from . import cache
from . import ffmpeg_ops as ops
from .schema import (FORMAT_DIMS, PREVIEW_FPS, PREVIEW_HEIGHT, MontageJob,
                     MontageJobStatus, RenderQuality, Timeline, Transition,
                     TransitionStyle)
from .storage import save_job

logger = logging.getLogger("videos_gen.montage")

#: Poids de chaque étape dans l'avancement affiché. La normalisation des plans
#: domine, parce que c'est elle qui consomme le temps : une barre qui reste
#: bloquée à 10 % pendant trois minutes puis saute à 100 % n'informe personne.
_POIDS: tuple[tuple[str, float], ...] = (
    ("plans", 0.62),
    ("assemblage", 0.16),
    ("audio", 0.12),
    ("filigrane", 0.06),
    ("livraison", 0.04),
)


def _renders_dir() -> Path:
    d = storage_root() / "renders"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _work_dir(job_id: str) -> Path:
    d = storage_root() / "montage_tmp" / job_id
    d.mkdir(parents=True, exist_ok=True)
    return d


# --------------------------------------------------------- Avancement --- #
def _base(etape: str) -> float:
    total = 0.0
    for nom, poids in _POIDS:
        if nom == etape:
            return total
        total += poids
    return total


def _poids(etape: str) -> float:
    return dict(_POIDS).get(etape, 0.0)


def _avancer(job: MontageJob, etape: str, fraction: float = 1.0, *,
             libelle: str | None = None, eta: float | None = None) -> None:
    """Met à jour l'avancement et enregistre — le client lit le job, pas les logs."""
    part = _base(etape) + _poids(etape) * max(0.0, min(1.0, fraction))
    job.progress = round(min(100.0, part * 100), 1)
    if libelle is not None:
        job.step = libelle
    if eta is not None:
        job.eta_seconds = max(0, int(round(eta)))
    job.touch()
    save_job(job)


# ------------------------------------------------------------ Profils --- #
def _dimensions(timeline: Timeline, quality: RenderQuality) -> tuple[int, int, int]:
    """Résolution et cadence selon le profil. Le ratio est toujours respecté."""
    w, h = FORMAT_DIMS[timeline.format]
    if quality is not RenderQuality.PREVIEW:
        return w, h, timeline.fps
    # Largeur arrondie à un nombre pair : libx264 refuse les dimensions impaires.
    pw = max(2, int(round(w * PREVIEW_HEIGHT / h / 2)) * 2)
    return pw, PREVIEW_HEIGHT, min(timeline.fps, PREVIEW_FPS)


def _parallelisme() -> int:
    """Nombre de plans normalisés en même temps.

    FFmpeg est déjà multi-thread : lancer autant de processus que de cœurs fait
    surtout s'écrouler un petit VPS. On vise la moitié des cœurs, au plus
    quatre, et KORA_MONTAGE_PARALLEL permet de trancher autrement.
    """
    try:
        force = int(os.environ.get("KORA_MONTAGE_PARALLEL", "0"))
    except ValueError:
        force = 0
    if force > 0:
        return force
    return max(1, min(4, (os.cpu_count() or 2) // 2))


def _watermark_for(timeline: Timeline) -> str | None:
    """Texte du filigrane, ou None si le rôle autorise son retrait."""
    from ..identity.entitlements import decide_watermark, get_entitlements
    from ..identity.schema import Role

    try:
        role = Role(timeline.role) if timeline.role else Role.FREE
    except ValueError:
        role = Role.FREE                      # rôle inconnu → défaut sûr
    ent = get_entitlements(role)

    text = timeline.watermark_text
    if timeline.charte_id:
        from ..identity.charters import get_charte
        charte = get_charte(timeline.charte_id)
        if charte is not None and charte.watermark_text:
            text = text or charte.watermark_text

    show, resolved = decide_watermark(ent, timeline.remove_watermark, text)
    return (resolved or "blvckUnlimited") if show else None


async def _synthesize_narration(text: str, out: Path) -> Path | None:
    """Voix off avec le meilleur provider gratuit disponible (Piper en tête)."""
    try:
        from ..voice.providers.registry import default_free_tts
        provider = default_free_tts()
        return await provider.synthesize(text, out, lang="fr")
    except Exception:  # noqa: BLE001 — la narration est un bonus, pas un bloquant
        logger.warning("Narration ignorée (aucun TTS disponible)", exc_info=True)
        return None


# ------------------------------------------------- Préparation d'un plan --- #
async def _preparer_habillage(index: int, clip, *, timeline: Timeline, work: Path,
                              w: int, h: int, fps: int, fast: bool) -> tuple[Path, bool]:
    """Élément d'habillage : rendu Remotion, puis normalisation comme tout plan.

    La normalisation n'est pas superflue : elle aligne l'encodage sur celui des
    autres plans (invariant I-01) et ajoute la piste de silence sans laquelle
    les fondus enchaînés échouent (invariant I-03).
    """
    from ..motion import render as motion

    source, _ = await motion.rendre(clip.motion, charte_id=timeline.charte_id,
                                    format=timeline.format.value, w=w, h=h, fps=fps,
                                    duree=clip.duration, travail=work)
    params = dict(kind="motion", duration=round(clip.duration, 3),
                  w=w, h=h, fps=fps, fast=fast)
    key = cache.clip_key(source, **params)
    deja = cache.lookup(key)
    if deja is not None:
        return deja, True
    produit = work / f"{index:04d}.mp4"
    # Le rendu est déjà au cadre exact : le recadrage « cover » est neutre, et
    # évite le coût du fond flouté qui n'aurait rien à remplir.
    await ops.normalize_video(source, produit, w=w, h=h, fps=fps,
                              duration=clip.duration, fit="cover", fast=fast)
    return cache.store(key, produit), False


async def _preparer_plan(index: int, clip, *, work: Path, w: int, h: int,
                         fps: int, fit: str, fast: bool,
                         timeline: Timeline | None = None) -> tuple[Path, bool]:
    """Normalise un plan, ou le reprend du cache. Renvoie (chemin, repris)."""
    if clip.motion is not None:
        if timeline is None:  # pragma: no cover — appel interne toujours complet
            raise ValueError("Habillage sans timeline : format et charte inconnus.")
        return await _preparer_habillage(index, clip, timeline=timeline, work=work,
                                         w=w, h=h, fps=fps, fast=fast)

    media = media_store.get(clip.media_id)
    if media is None:
        raise ValueError(f"Média introuvable pour le plan {index + 1}.")
    src = media_store.media_path(media.id, media.ext)
    if not src.exists():
        raise ValueError(f"Fichier manquant pour le plan {index + 1}.")
    if media.kind not in (MediaKind.PHOTO, MediaKind.VIDEO):
        raise ValueError(f"Le plan {index + 1} n'est ni une photo ni une vidéo.")

    # Le cadrage sur les visages ne sert qu'en mode « remplir » : ailleurs
    # l'image entière est conservée, et la détection serait du temps perdu.
    focus = (0.5, 0.5)
    if fit == "cover":
        try:
            from ..curation.analyze import face_focus
            focus = await asyncio.to_thread(face_focus, src)
        except Exception:  # noqa: BLE001 — le centrage par défaut reste valable
            focus = (0.5, 0.5)

    # Le fondu d'ouverture n'a de sens que sur le premier plan ; entre deux
    # plans, c'est le fondu enchaîné qui s'en charge.
    fade_in = clip.transition == Transition.FADE and index == 0

    params = dict(kind=media.kind.value, duration=round(clip.duration, 3),
                  in_point=round(clip.in_point, 3), text=clip.text,
                  ken_burns=clip.ken_burns, fade_in=fade_in, fit=fit,
                  w=w, h=h, fps=fps, focus=focus, fast=fast)
    key = cache.clip_key(src, **params)
    deja = cache.lookup(key)
    if deja is not None:
        return deja, True

    produit = work / f"{index:04d}.mp4"
    if media.kind == MediaKind.PHOTO:
        await ops.normalize_photo(src, produit, w=w, h=h, fps=fps,
                                  duration=clip.duration,
                                  ken_burns=clip.ken_burns, fade_in=fade_in,
                                  fit=fit, text=clip.text, focus=focus,
                                  fast=fast)
    else:
        await ops.normalize_video(src, produit, w=w, h=h, fps=fps,
                                  duration=clip.duration,
                                  in_point=clip.in_point, fade_in=fade_in,
                                  fit=fit, text=clip.text, focus=focus,
                                  fast=fast)
    return cache.store(key, produit), False


# ------------------------------------------------------------- Musique --- #
#: Analyses rythmiques déjà faites, par fichier (identité, taille, date).
_RYTHMES: dict[str, object] = {}


async def _rythme(chemin: Path, duree_utile: float):
    from ..music.beats import analyser
    st = chemin.stat()
    cle = f"{chemin}:{st.st_size}:{st.st_mtime_ns}:{int(duree_utile)}"
    if cle not in _RYTHMES:
        _RYTHMES[cle] = await analyser(chemin, duree_max=duree_utile)
    return _RYTHMES[cle]


async def _preparer_musique(job: MontageJob, timeline: Timeline):
    """Vérifie la licence, prépare les crédits, cale les coupes sur le rythme.

    Renvoie (chemin de la musique ou None, timeline — éventuellement une copie
    aux durées recalées). Rien n'échoue ici : au pire, la musique est jouée
    sans calage, et l'utilisateur sait pourquoi.
    """
    if not timeline.music_media_id:
        return None, timeline
    from ..music import licence, sync
    from ..motion.schema import DUREE_MIN, DUREE_MIN_BANDEAU

    m = media_store.get(timeline.music_media_id)
    chemin = media_store.media_path(m.id, m.ext) if m is not None else None
    if chemin is None or not chemin.exists():
        job.notices.append("Musique introuvable dans la médiathèque : montage "
                           "rendu sans musique.")
        return None, timeline

    verdict = licence.evaluer(m.license)
    if verdict.alerte:
        job.notices.append(verdict.alerte)
    # Crédit si la licence l'exige, ou par courtoisie quand l'auteur est connu —
    # jamais pour une musique générée : il n'y a pas d'auteur à citer.
    if verdict.attribution or (m.author and verdict.statut != "generee"):
        job.credits.append(licence.mention(m.name, m.author, m.license))

    if not timeline.beat_sync or len(timeline.clips) < 2:
        return chemin, timeline
    _avancer(job, "plans", 0.0, libelle="Analyse du rythme")
    try:
        rythme = await _rythme(chemin, timeline.total_duration + 15)
    except Exception:  # noqa: BLE001
        logger.warning("Analyse du rythme impossible", exc_info=True)
        job.notices.append("Coupes non calées : la musique n'a pas pu être analysée.")
        return chemin, timeline
    if not rythme.fiable:
        job.notices.append("Coupes non calées : le rythme de cette musique n'est pas "
                           "assez marqué pour s'y fier.")
        return chemin, timeline

    duree_musique = m.duration or rythme.duree
    temps = sync.temps_etendus(rythme.temps, duree_musique,
                               jusqua=timeline.total_duration + 5)
    minimums, maximums = [], []
    for c in timeline.clips:
        minimums.append(DUREE_MIN if c.motion else
                        DUREE_MIN_BANDEAU if c.lower_third else 0.6)
        media = media_store.get(c.media_id) if c.media_id else None
        if media is not None and media.kind == MediaKind.VIDEO and media.duration:
            maximums.append(max(0.1, media.duration - c.in_point))
        else:
            maximums.append(float("inf"))
    fondu = timeline.transition_style in (TransitionStyle.VARIED,
                                          TransitionStyle.DISSOLVE)
    durees = [c.duration for c in timeline.clips]
    nouvelles = sync.caler(durees, temps, fondu=fondu,
                           minimums=minimums, maximums=maximums)
    if nouvelles == durees:
        job.notices.append("Coupes non calées : aucun temps de la musique ne "
                           "convenait aux durées demandées.")
        return chemin, timeline
    copie = timeline.model_copy(deep=True)
    for clip, duree in zip(copie.clips, nouvelles):
        clip.duration = duree
    job.tempo_bpm = rythme.bpm
    return chemin, copie


# ------------------------------------------------- Bandeaux nom/fonction --- #
def _debuts(timeline: Timeline) -> list[float]:
    """Début de chaque plan dans la vidéo assemblée (fondus compris)."""
    fondu = timeline.transition_style in (TransitionStyle.VARIED,
                                          TransitionStyle.DISSOLVE)
    return ops.debuts_des_plans([c.duration for c in timeline.clips], fondu=fondu)


def _preparer_bandeaux(timeline: Timeline, *, work: Path, w: int, h: int,
                       avec_sous_titres: bool) -> Path | None:
    """Écrit le document ASS des bandeaux nom/fonction, ou renvoie None."""
    debuts = _debuts(timeline)
    bandeaux = [(debuts[i], debuts[i] + c.duration, c.lower_third)
                for i, c in enumerate(timeline.clips) if c.lower_third is not None]
    if not bandeaux:
        return None
    from ..motion import bandeau
    from ..motion.render import theme_pour

    from ..identity.actifs import gras_de_la_charte
    from ..identity.charters import get_charte

    theme = theme_pour(timeline.charte_id)
    gras = gras_de_la_charte(get_charte(timeline.charte_id)) if timeline.charte_id else None
    doc = bandeau.construire(
        bandeaux, w=w, h=h,
        accent=theme.get("accent", "#B8451F"),
        font=theme.get("font", "DejaVu Sans"),
        fond=theme.get("bg", "#0A0A0A"),
        texte=theme.get("fg", "#F1EBDF"),
        secondaire=theme.get("muted", "#C9C1B4"),
        vertical=h > w, avec_sous_titres=avec_sous_titres,
        gras=True if gras is None else gras)
    chemin = work / "bandeaux.ass"
    chemin.write_text(doc, encoding="utf-8")
    return chemin


def _dossier_police(timeline: Timeline) -> Path | None:
    """Dossier de la police envoyée avec la charte, pour libass."""
    if not timeline.charte_id:
        return None
    from ..identity.actifs import chemin_police
    from ..identity.charters import get_charte
    fichier = chemin_police(get_charte(timeline.charte_id))
    return fichier.parent if fichier else None


# --------------------------------------------------- Sous-titres animés --- #
def _intervalles_habillage(timeline: Timeline) -> list[tuple[float, float]]:
    """Intervalles où un élément d'habillage plein cadre est à l'écran."""
    debuts = _debuts(timeline)
    return [(debuts[i], debuts[i] + c.duration)
            for i, c in enumerate(timeline.clips) if c.motion is not None]



async def _preparer_sous_titres(job: MontageJob, timeline: Timeline, *,
                                voice_path: Path | None, bed: Path, work: Path,
                                w: int, h: int) -> Path | None:
    """Écrit le document ASS des sous-titres, ou renvoie None.

    Ne fait jamais échouer le rendu : une vidéo sans sous-titres vaut mieux
    qu'aucune vidéo. Mais tout renoncement est consigné dans `job.notices`,
    pour que l'utilisateur sache pourquoi ils manquent.
    """
    if not timeline.captions:
        return None
    from ..captions import service as captions
    from ..captions.ass import construire
    from ..captions.schema import CaptionLook

    _avancer(job, "audio", 0.8, libelle="Calage des sous-titres")
    try:
        if timeline.narration and timeline.narration.strip():
            res = await captions.pour_narration(timeline.narration, voice_path, work)
        else:
            # Sans voix off, seule la parole des rushes peut être sous-titrée.
            # Un montage de photos n'a que du silence : inutile de payer une
            # transcription pour l'apprendre.
            crete = await ops.max_volume(bed)
            if crete is None or crete <= ops._SILENCE_DB:
                job.notices.append(
                    "Sous-titres ignorés : ni voix off, ni parole dans les "
                    "rushes. Ajoute un texte de voix off pour en avoir.")
                return None
            res = await captions.pour_audio(bed, work)
    except Exception:  # noqa: BLE001
        logger.exception("Préparation des sous-titres en échec")
        job.notices.append("Sous-titres ignorés : erreur inattendue lors du calage.")
        return None

    if res.notice:
        job.notices.append(res.notice)
    if not res.words:
        return None

    # Pas de sous-titres par-dessus un élément d'habillage plein cadre : c'est
    # une composition typographique conçue pour être lue seule, et deux textes
    # qui se disputent l'écran sont la marque d'un montage amateur.
    masques = _intervalles_habillage(timeline)
    mots = [m for m in res.words
            if not any(a <= (m.start + m.end) / 2 < b for a, b in masques)]
    if not mots:
        job.notices.append("Sous-titres masqués : la voix off ne tombe que sur des "
                           "éléments d'habillage, qui portent déjà leur propre texte.")
        return None
    res = res.model_copy(update={"words": mots})

    look = captions.look_depuis_charte(
        timeline.charte_id, CaptionLook(style=timeline.caption_style))
    ass = work / "captions.ass"
    ass.write_text(construire(res.words, look, w, h,
                              uppercase=timeline.caption_uppercase),
                   encoding="utf-8")
    job.captions_source = res.source.value if res.source else None
    return ass


# ----------------------------------------------------------- Le rendu --- #
async def run_montage(job: MontageJob, timeline: Timeline,
                      quality: RenderQuality | None = None) -> None:
    """Exécute le montage. Met le job à jour à chaque étape (suivi côté UI)."""
    quality = quality or job.quality or RenderQuality.FINAL
    job.quality = quality
    fast = quality is RenderQuality.PREVIEW
    work = _work_dir(job.id)
    try:
        if not timeline.clips:
            raise ValueError("La timeline ne contient aucun plan.")

        job.status = MontageJobStatus.RUNNING
        job.queue_position = 0
        job.clips_total = len(timeline.clips)
        job.clips_done = 0
        job.clips_reused = 0
        _avancer(job, "plans", 0.0, libelle="Préparation des plans")

        # 0) Musique : licence, crédits, et calage des passages sur ses temps.
        #    Avant tout le reste : le calage change la durée des plans.
        music_path, timeline = await _preparer_musique(job, timeline)

        w, h, fps = _dimensions(timeline, quality)
        fit = timeline.fit_mode.value
        total = len(timeline.clips)

        # 1) Normaliser chaque plan : même vidéo ET même audio (sinon
        #    l'assemblage de sources hétérogènes casse). Plusieurs plans sont
        #    préparés en parallèle, et ceux qui n'ont pas changé depuis le
        #    rendu précédent sont repris du cache.
        parts: list[Path | None] = [None] * total
        depart = time.monotonic()
        verrou = asyncio.Semaphore(_parallelisme())

        async def _un_plan(i: int, clip) -> None:
            async with verrou:
                chemin, repris = await _preparer_plan(
                    i, clip, work=work, w=w, h=h, fps=fps, fit=fit, fast=fast,
                    timeline=timeline)
            parts[i] = chemin
            job.clips_done += 1
            if repris:
                job.clips_reused += 1
            faits = job.clips_done
            ecoule = time.monotonic() - depart
            reste = None
            if faits and faits < total:
                par_plan = ecoule / faits
                # Le reste du montage coûte, en gros, ce que coûtent les plans
                # au prorata des poids d'étapes.
                reste = par_plan * (total - faits) + \
                    par_plan * total * (1 - _poids("plans")) / _poids("plans")
            _avancer(job, "plans", faits / total,
                     libelle=f"Plan {faits}/{total}", eta=reste)

        await asyncio.gather(*(_un_plan(i, c)
                               for i, c in enumerate(timeline.clips)))
        plans: list[Path] = [p for p in parts if p is not None]
        if len(plans) != total:  # pragma: no cover — une exception aurait déjà levé
            raise ValueError("Un plan n'a pas pu être préparé.")
        if job.clips_reused:
            logger.info("Montage %s : %d/%d plan(s) repris du cache",
                        job.id, job.clips_reused, total)

        # 2) Assembler — fondus enchaînés ou coupes franches
        varied = timeline.transition_style == TransitionStyle.VARIED
        dissolve = varied or timeline.transition_style == TransitionStyle.DISSOLVE
        _avancer(job, "assemblage", 0.0,
                 libelle=("Transitions" if varied else
                          "Fondus enchaînés" if dissolve else "Assemblage"))
        bed = work / "bed.mp4"
        durations = [c.duration for c in timeline.clips]
        if dissolve and len(plans) > 1:
            await ops.concat_dissolve(plans, durations, bed, fps=fps,
                                      varied=varied, fast=fast)
        else:
            await ops.concat_cut(plans, bed)
        _avancer(job, "assemblage", 1.0)

        # 3) Piste son : son d'origine + voix off + musique, normalisé
        voice_path = None
        if timeline.narration:
            _avancer(job, "audio", 0.0, libelle="Voix off")
            voice_path = await _synthesize_narration(timeline.narration,
                                                     work / "voice.wav")

        # Toujours mixer : même sans voix ni musique, on normalise le loudness.
        _avancer(job, "audio", 0.4, libelle="Mixage audio")
        current = work / "mixed.mp4"
        await ops.mix_tracks(bed, current, voice=voice_path, music=music_path)
        _avancer(job, "audio", 1.0)

        # 4) Sous-titres animés et bandeaux nom/fonction → documents ASS
        ass_path = await _preparer_sous_titres(job, timeline, voice_path=voice_path,
                                               bed=bed, work=work, w=w, h=h)
        bandeaux = _preparer_bandeaux(timeline, work=work, w=w, h=h,
                                      avec_sous_titres=ass_path is not None)

        # 5) Bandeaux, sous-titres et filigrane, gravés en une seule passe.
        #    Le filigrane est décidé selon le rôle, jamais par le client.
        wm = _watermark_for(timeline)
        documents = [p for p in (bandeaux, ass_path) if p is not None]
        if wm or documents:
            libelle = "Incrustations" if documents else "Filigrane"
            _avancer(job, "filigrane", 0.0, libelle=libelle)
            marked = work / "marked.mp4"
            await ops.burn_overlays(current, marked, height=h, watermark_text=wm,
                                    ass_paths=documents, fast=fast,
                                    fonts_dir=_dossier_police(timeline))
            current = marked
        _avancer(job, "filigrane", 1.0)

        # 6) Livrer
        _avancer(job, "livraison", 0.0, libelle="Finalisation")
        final = _renders_dir() / f"{job.id}.mp4"
        shutil.move(str(current), str(final))
        job.video_url = f"/renders/{final.name}"
        job.status = MontageJobStatus.SUCCEEDED
        job.eta_seconds = 0
        job.queue_position = None
        _avancer(job, "livraison", 1.0, libelle="Terminé")
        logger.info("Montage %s terminé en %.1f s (%s, %d plan(s), %d repris)",
                    job.id, time.monotonic() - depart, quality.value, total,
                    job.clips_reused)

    except Exception as exc:  # noqa: BLE001
        logger.exception("Montage %s échoué", job.id)
        job.status = MontageJobStatus.FAILED
        job.error = str(exc)
        job.eta_seconds = None
        job.queue_position = None
        job.touch()
        save_job(job)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        # Le cache ne doit jamais faire tomber le serveur par manque de disque.
        try:
            await asyncio.to_thread(cache.sweep)
        except Exception:  # noqa: BLE001 — le nettoyage n'est jamais bloquant
            logger.warning("Nettoyage du cache de montage ignoré", exc_info=True)

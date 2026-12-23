"""Opérations FFmpeg du montage — qualité de sortie « pro ».

Principes tenus ici :

1. **Normalisation avant assemblage.** Chaque plan sort avec exactement les
   mêmes paramètres vidéo ET audio. Sans cela, assembler un rush de téléphone,
   un clip stock et une photo casse le montage.
2. **Le son des rushes est conservé.** Un plan sans audio reçoit une piste de
   silence, afin que tous les plans restent concaténables.
3. **Le cadre est rempli** (recadrage) plutôt que complété par des bandes
   noires : le letterbox est le premier signe d'un montage amateur.
4. **Le mixage final est normalisé en loudness** (EBU R128, ‑14 LUFS, cible des
   plateformes sociales), avec atténuation de la musique sous la voix.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
from pathlib import Path

logger = logging.getLogger("videos_gen.montage")

#: Encodage vidéo identique pour tous les plans → concaténation sans ré-encodage.
_VENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
         "-pix_fmt", "yuv420p"]
#: Profil de prévisualisation : on échange de la qualité contre du temps. Il
#: sert à juger l'ordre, le rythme et les titres, jamais à livrer.
#: Invariant I-01 préservé : tous les plans d'un même rendu partagent le même
#: profil, c'est le rendu entier qui est rapide ou définitif.
_VENC_FAST = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "30",
              "-pix_fmt", "yuv420p"]


def _venc(fast: bool = False) -> list[str]:
    return list(_VENC_FAST if fast else _VENC)
#: Encodage audio identique pour tous les plans (indispensable au concat).
_AENC = ["-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k"]
_MUX = ["-movflags", "+faststart"]

#: Durée d'un fondu enchaîné entre deux plans.
DISSOLVE = 0.45

#: Transitions utilisées en mode « varié », dans cet ordre, en boucle.
#: Choisies pour rester sobres : un récap doit respirer, pas clignoter.
VARIED_TRANSITIONS = (
    "fade", "slideleft", "smoothup", "circleopen",
    "fade", "slideright", "smoothdown", "wipeleft",
)

_FONTS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)


async def _run(*cmd: str, cwd: Path | None = None) -> None:
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        cwd=str(cwd) if cwd else None)
    _, err = await proc.communicate()
    if proc.returncode != 0:
        tail = (err or b"").decode(errors="replace")[-600:]
        raise RuntimeError(f"ffmpeg: {tail}")


async def duration_of(path: Path) -> float | None:
    """Durée du média en secondes, ou None si indéterminable."""
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "json", str(path),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await proc.communicate()
    try:
        return float(json.loads(out or b"{}")["format"]["duration"])
    except Exception:  # noqa: BLE001
        return None


#: Volume crête en dessous duquel une piste est considérée comme silencieuse.
_SILENCE_DB = -70.0


async def max_volume(path: Path) -> float | None:
    """Volume crête de la piste audio, en dB (None si indéterminable).

    Sert à reconnaître une piste intégralement silencieuse — un montage de
    photos sans musique ni voix off n'a que du silence, et le silence ne se
    normalise pas (voir `mix_tracks`)."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-i", str(path), "-af", "volumedetect",
        "-f", "null", "-",
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    m = re.findall(r"max_volume:\s*(-?\d+(?:\.\d+)?) dB",
                   (err or b"").decode(errors="replace"))
    return float(m[-1]) if m else None


async def duree_flux(path: Path, flux: str = "a") -> float | None:
    """Durée d'un flux (« a » son, « v » image), en secondes, ou None.

    À distinguer de la durée du conteneur, qui vaut la plus longue des deux :
    un son tronqué y est invisible — c'est ainsi qu'un défaut a pu passer.
    """
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-select_streams", f"{flux}:0",
        "-show_entries", "stream=duration", "-of", "csv=p=0", str(path),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await proc.communicate()
    try:
        return float((out or b"").decode().strip().split("\n")[0])
    except ValueError:
        return None


async def has_audio(path: Path) -> bool:
    """Le fichier porte-t-il une piste audio exploitable ?"""
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-select_streams", "a",
        "-show_entries", "stream=codec_type", "-of", "json", str(path),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await proc.communicate()
    try:
        return bool(json.loads(out or b"{}").get("streams"))
    except Exception:  # noqa: BLE001
        return False


# --------------------------------------------------------------- Filtres --- #
def _frame_filter(w: int, h: int, fit: str,
                  focus: tuple[float, float] = (0.5, 0.5)) -> str:
    """Mise au format d'un média au mauvais ratio.

    - `blur` (défaut) : l'image entière est posée sur un fond flouté tiré
      d'elle-même. **Rien n'est coupé et il n'y a pas de bandes noires** —
      c'est la réponse aux photos de groupe où le recadrage perdait des gens.
    - `cover` : remplit le cadre en recadrant, centré sur `focus` (barycentre
      des visages quand il y en a) plutôt qu'au milieu de l'image.
    - `contain` : conserve tout, avec des bandes noires.
    """
    if fit == "contain":
        return (f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2")
    if fit == "blur":
        return (
            f"split=2[bg][fg];"
            f"[bg]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
            f"gblur=sigma=28,eq=brightness=-0.07[bgb];"
            f"[fg]scale={w}:{h}:force_original_aspect_ratio=decrease[fgs];"
            f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2"
        )
    fx, fy = focus
    return (f"scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h}:(iw-ow)*{fx:.3f}:(ih-oh)*{fy:.3f}")


def _ken_burns_filter(w: int, h: int, fps: int, duration: float, fit: str,
                      focus: tuple[float, float] = (0.5, 0.5)) -> str:
    """Zoom lent sur une image fixe : évite l'effet diaporama."""
    frames = max(1, int(round(duration * fps)))
    big_w, big_h = w * 2, h * 2
    base = _frame_filter(big_w, big_h, fit, focus)
    return (f"{base},zoompan=z='min(zoom+0.0012,1.12)':"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"d={frames}:s={w}x{h}:fps={fps}")


def _font_file() -> str | None:
    for f in _FONTS:
        if Path(f).exists():
            return f
    return None


def _esc_drawtext(text: str) -> str:
    """Échappe le texte pour drawtext (\\ : ' %)."""
    return (text.replace("\\", "\\\\").replace(":", "\\:")
                .replace("'", "\\'").replace("%", "\\%"))


def _title_filter(text: str, w: int, h: int) -> str:
    """Titre incrusté, bas-centré, lisible sur n'importe quelle image."""
    size = max(22, int(h / 22))
    font = _font_file()
    f = f"fontfile={font}:" if font else ""
    return (f"drawtext={f}text='{_esc_drawtext(text)}':"
            f"fontcolor=white:fontsize={size}:"
            f"borderw={max(2, size // 14)}:bordercolor=black@0.85:"
            f"box=1:boxcolor=black@0.35:boxborderw={max(8, size // 2)}:"
            f"x=(w-tw)/2:y=h-th-{int(h * 0.12)}")


def _silence_input() -> list[str]:
    return ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]


async def ensure_audio(path: Path, duration: float) -> None:
    """Garantit qu'un plan porte une piste son, quelle que soit la version
    de FFmpeg.

    Les versions ne se comportent pas pareil quand on ajoute une piste de
    silence à une image fixe : certaines l'écrivent, d'autres la suppriment.
    Plutôt que de parier sur le comportement, on **vérifie** et on répare —
    la vidéo est simplement recopiée, sans ré-encodage ni perte."""
    if await has_audio(path):
        # Présente ne veut pas dire complète : sous FFmpeg 5.1, une piste son
        # pouvait finir ~0,9 s avant l'image, sans erreur. On vérifie la durée.
        son = await duree_flux(path, "a")
        if son is None or son >= duration - 0.05:
            return
        repaired = path.with_name(path.stem + ".withaudio.mp4")
        await _run("ffmpeg", "-y", "-i", str(path),
                   "-map", "0:v:0", "-map", "0:a:0", "-c:v", "copy",
                   "-af", f"apad=whole_dur={duration:.3f}", *_AENC,
                   "-t", f"{duration:.3f}", *_MUX, str(repaired))
        repaired.replace(path)
        logger.info("Piste son complétée au plan %s (%.2f s → %.2f s)",
                    path.name, son, duration)
        return
    repaired = path.with_name(path.stem + ".withaudio.mp4")
    await _run("ffmpeg", "-y", "-i", str(path), *_silence_input(),
               "-map", "0:v:0", "-map", "1:a:0",
               "-c:v", "copy", *_AENC, "-t", f"{duration:.3f}",
               *_MUX, str(repaired))
    repaired.replace(path)
    logger.info("Piste son ajoutée au plan %s (FFmpeg l'avait omise)", path.name)


# ---------------------------------------------------------- Normalisation --- #
async def normalize_photo(src: Path, out: Path, *, w: int, h: int, fps: int,
                          duration: float, ken_burns: bool = False,
                          fade_in: bool = False, fit: str = "blur",
                          text: str | None = None,
                          focus: tuple[float, float] = (0.5, 0.5),
                          fast: bool = False) -> Path:
    """Photo → plan vidéo de `duration` secondes (avec piste de silence).

    Bornage par `-t` seul, pour l'image ET le son :
    - le zoom lent (`zoompan`) reçoit une image unique, NON bouclée : il émet
      exactement ses images puis s'arrête (une entrée bouclée multipliait la
      durée — 2 s rendues en 100 s, invariant I-08) ;
    - plus de `-frames:v`. Sous FFmpeg 5.1, cette limite fermait tout le
      fichier dès la dernière image confiée à l'encodeur, alors que le son
      n'était écrit que jusque-là : chaque plan photo perdait ~0,9 s de son
      (le retard de l'encodeur), et la musique s'arrêtait avant la fin des
      montages. Mesuré sous 5.1.1 ; invisible sous 6.x."""
    # En fond flouté, le zoom est désactivé : la promesse du mode est que
    # l'image entière reste visible, or un zoom la recadre.
    if ken_burns and fit != "blur":
        vf = _ken_burns_filter(w, h, fps, duration, fit, focus)
    else:
        ken_burns = False
        vf = f"{_frame_filter(w, h, fit, focus)},fps={fps}"
    vf += ",setsar=1,format=yuv420p"
    if text:
        vf += "," + _title_filter(text, w, h)
    if fade_in:
        vf += ",fade=t=in:st=0:d=0.4"

    cmd = ["ffmpeg", "-y"]
    if not ken_burns:
        cmd += ["-loop", "1"]
    # Bornage explicite (-t) plutôt que -shortest : avec une piste de silence
    # infinie, FFmpeg 5.1 supprime purement l'audio là où la 6.x le conserve.
    # Le montage se retrouvait alors sans son selon la version installée.
    cmd += ["-i", str(src), *_silence_input(),
            "-map", "0:v:0", "-map", "1:a:0",
            "-vf", vf, "-r", str(fps),
            "-t", f"{duration:.3f}",
            *_venc(fast), *_AENC, *_MUX, str(out)]
    await _run(*cmd)
    await ensure_audio(out, duration)
    return out


async def normalize_video(src: Path, out: Path, *, w: int, h: int, fps: int,
                          duration: float, in_point: float = 0.0,
                          fade_in: bool = False, fit: str = "blur",
                          text: str | None = None,
                          focus: tuple[float, float] = (0.5, 0.5),
                          fast: bool = False) -> Path:
    """Extrait d'une vidéo normalisé au format cible, **son conservé**."""
    vf = f"{_frame_filter(w, h, fit, focus)},fps={fps},setsar=1,format=yuv420p"
    if text:
        vf += "," + _title_filter(text, w, h)
    if fade_in:
        vf += ",fade=t=in:st=0:d=0.4"

    src_has_audio = await has_audio(src)
    cmd = ["ffmpeg", "-y"]
    if in_point > 0:
        cmd += ["-ss", f"{in_point:.3f}"]          # seek avant -i : rapide
    cmd += ["-i", str(src)]
    if not src_has_audio:
        cmd += _silence_input()                     # garder tous les plans concaténables
        cmd += ["-map", "0:v:0", "-map", "1:a:0"]
    else:
        cmd += ["-map", "0:v:0", "-map", "0:a:0"]
    # -t borne la sortie (voir normalize_photo : -shortest n'est pas fiable
    # d'une version de FFmpeg à l'autre quand une piste de silence est ajoutée).
    cmd += ["-t", f"{duration:.3f}", "-vf", vf, "-r", str(fps),
            *_venc(fast), *_AENC, *_MUX, str(out)]
    await _run(*cmd)
    await ensure_audio(out, duration)
    return out


# -------------------------------------------------------------- Assemblage --- #
async def concat_cut(parts: list[Path], out: Path) -> Path:
    """Coupes franches : démuxeur concat, sans ré-encodage (rapide)."""
    if not parts:
        raise ValueError("Aucun plan à assembler.")
    listing = out.parent / f"{out.stem}.concat.txt"
    quote = chr(39)
    listing.write_text(
        "".join(f"file {quote}{str(p).replace(quote, quote + chr(92) + quote + quote)}{quote}\n"
                for p in parts),
        encoding="utf-8",
    )
    try:
        await _run("ffmpeg", "-y", "-f", "concat", "-safe", "0",
                   "-i", str(listing), "-c", "copy", *_MUX, str(out))
    finally:
        listing.unlink(missing_ok=True)
    return out


#: Au-delà, on fond par groupes plutôt qu'en une seule commande : un album de
#: plusieurs dizaines de photos saturerait un unique graphe de filtres.
_MAX_XFADE_INPUTS = 12


async def concat_dissolve(parts: list[Path], durations: list[float], out: Path,
                          *, fps: int, d: float = DISSOLVE,
                          varied: bool = False, fast: bool = False) -> Path:
    """Enchaînements entre plans, par groupes si le montage est long.

    `varied` fait tourner les transitions (glissements, volets, ouverture en
    cercle) au lieu du seul fondu, pour éviter la monotonie."""
    if len(parts) == 1:
        return await concat_cut(parts, out)
    if len(parts) <= _MAX_XFADE_INPUTS:
        await _dissolve_chain(parts, durations, out, fps=fps, d=d,
                              varied=varied, fast=fast)
        return out

    groups: list[Path] = []
    group_durations: list[float] = []
    for gi in range(0, len(parts), _MAX_XFADE_INPUTS):
        chunk = parts[gi:gi + _MAX_XFADE_INPUTS]
        chunk_dur = durations[gi:gi + _MAX_XFADE_INPUTS]
        if len(chunk) == 1:
            groups.append(chunk[0])
            group_durations.append(chunk_dur[0])
            continue
        gout = out.parent / f"{out.stem}.g{gi // _MAX_XFADE_INPUTS:03d}.mp4"
        total = await _dissolve_chain(chunk, chunk_dur, gout, fps=fps, d=d,
                                      varied=varied, offset_index=gi, fast=fast)
        # Sur FFmpeg 5.1 (version de l'image de production), `acrossfade` sur un
        # lot court peut n'émettre aucune trame audio : le conteneur sort alors
        # SANS piste son, et sans erreur. La recombinaison des lots échoue
        # ensuite sur « [0:a] matches no streams », et tout l'album est perdu.
        # Même principe que pour les plans : on vérifie, on répare.
        await ensure_audio(gout, total)
        groups.append(gout)
        group_durations.append(total)

    # Les groupes sont eux-mêmes enchaînés en fondu (récursif si besoin).
    return await concat_dissolve(groups, group_durations, out, fps=fps, d=d,
                                 varied=varied, fast=fast)


def debuts_des_plans(durations: list[float], *, fondu: bool,
                     d: float = DISSOLVE) -> list[float]:
    """Instant où chaque plan commence dans la vidéo assemblée, en secondes.

    Avec des fondus enchaînés, chaque plan chevauche le précédent : il commence
    avant la fin de celui-ci. La formule est celle de `_dissolve_chain` — un
    test vérifie qu'elles ne divergent pas, car des sous-titres masqués au
    mauvais instant seraient pires que pas de masquage du tout.
    """
    if not durations:
        return []
    if not fondu or len(durations) == 1:
        debuts, t = [], 0.0
        for dur in durations:
            debuts.append(round(t, 3))
            t += dur
        return debuts
    debuts = [0.0]
    acc = durations[0]
    for i in range(1, len(durations)):
        di = max(0.1, min(d, durations[i] / 2, durations[i - 1] / 2))
        debuts.append(round(max(0.0, acc - di), 3))
        acc = acc + durations[i] - di
    return debuts


async def _dissolve_chain(parts: list[Path], durations: list[float], out: Path,
                          *, fps: int, d: float, varied: bool = False,
                          offset_index: int = 0, fast: bool = False) -> float:
    """Une passe de fondus enchaînés (xfade vidéo + acrossfade audio).

    Les plans se chevauchent : la durée totale diminue d'autant, ce qui est le
    comportement attendu d'un fondu enchaîné. Renvoie la durée obtenue."""
    cmd: list[str] = ["ffmpeg", "-y"]
    for p in parts:
        cmd += ["-i", str(p)]

    fc: list[str] = []
    v_cur = "[0:v]"
    acc = durations[0]
    #: position de début de chaque plan sur la timeline, et durée du fondu à
    #: son entrée et à sa sortie — l'audio suivra exactement ces valeurs.
    starts = [0.0]
    fades_in = [0.0]
    fades_out = [0.0] * len(parts)
    for i in range(1, len(parts)):
        # le fondu ne peut dépasser la moitié du plus court des deux plans
        di = max(0.1, min(d, durations[i] / 2, durations[i - 1] / 2))
        offset = max(0.0, acc - di)
        kind = (VARIED_TRANSITIONS[(offset_index + i - 1) % len(VARIED_TRANSITIONS)]
                if varied else "fade")
        fc.append(f"{v_cur}[{i}:v]xfade=transition={kind}:duration={di:.3f}:"
                  f"offset={offset:.3f}[v{i}]")
        v_cur = f"[v{i}]"
        starts.append(offset)
        fades_in.append(di)
        fades_out[i - 1] = di
        acc = acc + durations[i] - di

    # Audio : chaque plan est posé à sa position sur la timeline, avec un fondu
    # linéaire à l'entrée et à la sortie, puis les pistes sont sommées.
    #
    # On n'enchaîne PAS des `acrossfade` : sur FFmpeg 5.1 (version de l'image de
    # production), une telle chaîne peut n'émettre aucune trame audio dès que
    # les plans sont nombreux et courts. Le fichier sort alors sans piste son et
    # sans erreur — montage muet, ou recollage des lots impossible. Placer puis
    # sommer donne le même résultat sonore (deux fondus linéaires se somment à
    # 1) de façon identique d'une version à l'autre, et cale l'audio exactement
    # sur les positions des fondus vidéo.
    labels: list[str] = []
    for i in range(len(parts)):
        chain = [f"[{i}:a]atrim=0:{durations[i]:.3f}", "asetpts=PTS-STARTPTS"]
        if fades_in[i] > 0:
            chain.append(f"afade=t=in:curve=tri:st=0:d={fades_in[i]:.3f}")
        if fades_out[i] > 0:
            st = max(0.0, durations[i] - fades_out[i])
            chain.append(f"afade=t=out:curve=tri:st={st:.3f}:d={fades_out[i]:.3f}")
        if starts[i] > 0:
            chain.append(f"adelay={int(round(starts[i] * 1000))}:all=1")
        fc.append(",".join(chain) + f"[a{i}]")
        labels.append(f"[a{i}]")

    if len(labels) > 1:
        fc.append(f"{''.join(labels)}amix=inputs={len(labels)}:"
                  f"duration=longest:normalize=0[aout]")
        a_out = "[aout]"
    else:
        a_out = "[a0]"

    cmd += ["-filter_complex", ";".join(fc),
            "-map", v_cur, "-map", a_out,
            "-r", str(fps), "-t", f"{acc:.3f}",
            *_venc(fast), *_AENC, *_MUX, str(out)]
    await _run(*cmd)
    # Filet de sécurité : quelle que soit la version de FFmpeg, on ne livre
    # jamais un assemblage sans piste son (le mixage et le recollage en
    # dépendent).
    await ensure_audio(out, acc)
    return acc


# ------------------------------------------------------------------ Audio --- #
async def mix_tracks(video_in: Path, out: Path, *, voice: Path | None = None,
                     music: Path | None = None, music_volume: float = 0.35) -> Path:
    """Mixe son d'origine + voix off + musique, puis normalise le loudness.

    La musique est atténuée sous la voix par compression sidechain (ducking),
    comme le ferait un monteur. Sortie calée sur ‑14 LUFS (cible sociale)."""
    cmd: list[str] = ["ffmpeg", "-y", "-i", str(video_in)]
    idx = 1
    video_duration = await duration_of(video_in)

    # Garde-fou : si la vidéo assemblée n'a pas de piste son (selon la version
    # de FFmpeg ou la nature des sources), on en fabrique une silencieuse.
    # Sans cela le filtre [0:a] échoue et tout le montage est perdu au mixage.
    base_audio = "[0:a]"
    if not await has_audio(video_in):
        cmd += _silence_input()
        base_audio = f"[{idx}:a]"
        idx += 1

    voice_i = music_i = None
    if voice is not None:
        cmd += ["-i", str(voice)]; voice_i = idx; idx += 1
    if music is not None:
        # la musique boucle si elle est plus courte que la vidéo
        cmd += ["-stream_loop", "-1", "-i", str(music)]; music_i = idx; idx += 1

    fc: list[str] = [f"{base_audio}volume=1.0[src]"]
    sources = ["[src]"]

    if voice_i is not None:
        fc.append(f"[{voice_i}:a]volume=1.0[vo]")
    if music_i is not None:
        # La musique entre en fondu. Sa SORTIE se fait sur le mélange, après la
        # normalisation (plus bas) : faite ici, `loudnorm` la compensait en
        # partie (mesuré : 8 dB d'atténuation au lieu de ~14).
        fondus = ",afade=t=in:d=0.6:curve=tri" if video_duration and video_duration > 3.0 else ""
        fc.append(f"[{music_i}:a]volume={music_volume}{fondus}[mus]")
        if voice_i is not None:
            # ducking : la voix pilote l'atténuation de la musique
            fc.append("[mus][vo]sidechaincompress=threshold=0.03:ratio=10:"
                      "attack=15:release=400[musd]")
            sources += ["[vo]", "[musd]"]
        else:
            sources.append("[mus]")
    elif voice_i is not None:
        sources.append("[vo]")

    # `loudnorm` analyse par fenêtres de 3 s. Sur une piste intégralement
    # silencieuse plus courte que cela, il émet des valeurs NaN et l'encodeur
    # AAC s'arrête : TOUT le montage est perdu, avec un message illisible.
    # Cas réel : un montage d'une seule photo, sans musique ni voix off.
    # Normaliser le silence n'a de toute façon aucun sens, on s'en abstient.
    normalise = True
    if voice is None and music is None:
        crete = await max_volume(video_in)
        normalise = crete is not None and crete > _SILENCE_DB
        if not normalise:
            logger.info("Piste muette : normalisation de loudness ignorée (%s)",
                        video_in.name)
    loud = ",loudnorm=I=-14:TP=-1.5:LRA=11" if normalise else ""
    # Fondu de fin sur le MÉLANGE, après la normalisation. `loudnorm` remonte
    # les passages faibles pour tenir un volume constant : appliqué après le
    # fondu de sortie de la musique, il l'écrasait (mesuré : 8 dB d'atténuation
    # au lieu de ~14). Placé en dernier, rien ne peut plus le compenser — c'est
    # la règle du mastering.
    if music is not None and video_duration and video_duration > 3.0:
        fin = min(1.8, video_duration * 0.15)
        loud += f",afade=t=out:st={video_duration - fin:.3f}:d={fin:.3f}:curve=tri"

    if len(sources) > 1:
        fc.append(f"{''.join(sources)}amix=inputs={len(sources)}:"
                  f"duration=first:dropout_transition=0{loud}[aout]")
    else:
        fc.append(f"[src]anull{loud}[aout]")

    cmd += ["-filter_complex", ";".join(fc),
            "-map", "0:v:0", "-map", "[aout]",
            "-c:v", "copy", *_AENC]
    # Bornage sur la durée réelle de la vidéo : les pistes ajoutées (silence,
    # musique bouclée) sont infinies et déborderaient sinon.
    cmd += ["-t", f"{video_duration:.3f}"] if video_duration else ["-shortest"]
    cmd += [*_MUX, str(out)]
    await _run(*cmd)
    return out


# -------------------------------------------------------------- Filigrane --- #
def _watermark_filter(text: str, height: int) -> str:
    size = max(14, int(height / 40))
    font = _font_file()
    f = f"fontfile={font}:" if font else ""
    return (f"drawtext={f}text='{_esc_drawtext(text)}':"
            f"fontcolor=white@0.72:fontsize={size}:"
            f"box=1:boxcolor=black@0.22:boxborderw={max(5, size // 3)}:"
            f"x=w-tw-{size}:y=h-th-{size}")


#: Dossiers de polices passés à libass, en plus de fontconfig : la police d'une
#: charte installée dans l'un d'eux est alors trouvée sans configuration.
_FONT_DIRS = ("/usr/share/fonts", "/usr/local/share/fonts")


def option_sous_titres(nom: str, polices: str | None) -> str:
    """Filtre libass pour un document ASS du dossier de travail."""
    option = f"subtitles=filename={nom}"
    if polices:
        option += f":fontsdir={polices}"
    return option


async def burn_overlays(src: Path, out: Path, *, height: int,
                        watermark_text: str | None = None,
                        ass_path: Path | None = None,
                        ass_paths: list[Path] | None = None,
                        fonts_dir: Path | None = None,
                        fast: bool = False) -> Path:
    """Incruste bandeaux, sous-titres animés et filigrane, en UNE seule passe.

    Tout est gravé dans les pixels : un ré-encodage par surcouche dégraderait
    l'image à chaque fois et multiplierait le temps de cette étape. L'ordre
    compte — dans l'ordre des documents ASS fournis, puis le filigrane en
    dernier, donc au-dessus de tout : il ne doit jamais pouvoir être masqué.
    """
    documents = [p for p in ([ass_path] if ass_path else []) + list(ass_paths or [])
                 if p is not None]
    filtres: list[str] = []
    dossier = None
    if documents:
        # libass reçoit un nom de fichier simple, résolu depuis le dossier de
        # travail : aucun échappement de chemin à risque dans le graphe de
        # filtres (les deux-points et apostrophes d'un chemin y sont piégeux).
        dossier = documents[0].parent
        if any(p.parent != dossier for p in documents):
            raise ValueError("Les documents ASS d'une même passe doivent partager "
                             "un dossier.")
        # La police de la charte (envoyée par le client) est COPIÉE dans le
        # dossier de travail et désignée par un nom relatif, comme les
        # documents : aucun chemin de stockage à échapper dans le graphe de
        # filtres. Les polices du système restent trouvées par fontconfig.
        polices = next((d for d in _FONT_DIRS if Path(d).is_dir()), None)
        if fonts_dir and fonts_dir.is_dir():
            copie = dossier / "polices"
            copie.mkdir(exist_ok=True)
            for f in fonts_dir.iterdir():
                if f.suffix.lower() in (".ttf", ".otf") and f.is_file():
                    shutil.copyfile(f, copie / f.name)
            polices = "polices"
        for doc in documents:
            filtres.append(option_sous_titres(doc.name, polices))
    if watermark_text:
        filtres.append(_watermark_filter(watermark_text, height))

    if not filtres:
        shutil.copyfile(src, out)
        return out
    await _run("ffmpeg", "-y", "-i", str(src.resolve()), "-vf", ",".join(filtres),
               *_venc(fast), "-c:a", "copy", *_MUX, str(out.resolve()),
               cwd=dossier)
    return out


async def burn_watermark(src: Path, out: Path, text: str, *, height: int,
                         fast: bool = False) -> Path:
    """Incruste le filigrane dans l'image (non retirable après coup).

    Décidé côté serveur selon le rôle : un utilisateur gratuit ne peut pas
    l'enlever, puisqu'il est gravé dans les pixels au rendu."""
    return await burn_overlays(src, out, height=height, watermark_text=text,
                               fast=fast)

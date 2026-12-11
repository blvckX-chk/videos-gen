"""Persistance : l'état doit survivre à un redémarrage.

Le modèle est un cache mémoire en écriture immédiate (write-through) rechargé
au démarrage. Deux choses doivent être vraies : rien n'est perdu, et rien ne
reste bloqué « en cours » après un redémarrage.
"""
from __future__ import annotations

import time

from app import db
from app.montage import storage as montage_store
from app.montage.schema import (FitMode, MontageJob, MontageJobStatus,
                                Timeline, TimelineClip, TransitionStyle,
                                VideoFormat)

COLLECTION = "tests_persistance"


# ------------------------------------------------------- Couche SQLite --- #
def test_ecriture_puis_relecture() -> None:
    db.put(COLLECTION, "a", {"valeur": 1, "texte": "accentué é à ù"})
    assert db.get(COLLECTION, "a")["texte"] == "accentué é à ù"


def test_relecture_d_une_cle_absente_rend_none() -> None:
    assert db.get(COLLECTION, "jamais-ecrite") is None


def test_la_date_de_creation_survit_a_une_mise_a_jour() -> None:
    """Sans cela, l'ordre d'affichage change à chaque enregistrement."""
    db.put(COLLECTION, "b", {"v": 1})
    premiere = db._c().execute(
        "SELECT created_at FROM kv WHERE collection=? AND id=?",
        (COLLECTION, "b")).fetchone()[0]

    time.sleep(0.01)
    db.put(COLLECTION, "b", {"v": 2})

    seconde = db._c().execute(
        "SELECT created_at FROM kv WHERE collection=? AND id=?",
        (COLLECTION, "b")).fetchone()[0]
    assert seconde == premiere, "created_at a été écrasé par la mise à jour."
    assert db.get(COLLECTION, "b")["v"] == 2


def test_suppression() -> None:
    db.put(COLLECTION, "c", {"v": 1})
    assert db.delete(COLLECTION, "c") is True
    assert db.get(COLLECTION, "c") is None
    assert db.delete(COLLECTION, "c") is False


def test_listage_d_une_collection() -> None:
    for i in range(3):
        db.put("tests_listage", f"k{i}", {"i": i})
    assert len(db.all("tests_listage")) == 3
    assert db.all("collection_vide") == []


# ----------------------------------------------- Timelines et travaux --- #
def _timeline() -> Timeline:
    return Timeline(
        name="Bootcamp",
        format=VideoFormat.VERTICAL,
        fit_mode=FitMode.BLUR,
        transition_style=TransitionStyle.VARIED,
        clips=[TimelineClip(media_id="m1", duration=2.5, ken_burns=True,
                            text="Jour 1"),
               TimelineClip(media_id="m2", duration=3.0)],
        narration="Bienvenue au bootcamp.",
    )


def test_une_timeline_se_recharge_a_l_identique() -> None:
    t = montage_store.save_timeline(_timeline())
    montage_store._TIMELINES.clear()          # simule un redémarrage
    assert montage_store.get_timeline(t.id) is None

    montage_store.rehydrate()

    recharge = montage_store.get_timeline(t.id)
    assert recharge is not None, "La timeline n'a pas survécu au redémarrage."
    assert recharge.name == "Bootcamp"
    assert recharge.format == VideoFormat.VERTICAL
    assert recharge.fit_mode == FitMode.BLUR
    assert recharge.transition_style == TransitionStyle.VARIED
    assert len(recharge.clips) == 2
    assert recharge.clips[0].text == "Jour 1"
    assert recharge.clips[0].ken_burns is True
    assert recharge.total_duration == 5.5


def test_les_defauts_de_qualite_sont_bien_ceux_attendus() -> None:
    """Fond flouté et transitions variées sont les défauts décidés après le
    premier rendu (rien n'est coupé, les transitions ne se répètent pas)."""
    t = Timeline()
    assert t.fit_mode == FitMode.BLUR
    assert t.transition_style == TransitionStyle.VARIED
    assert t.format == VideoFormat.VERTICAL
    assert t.remove_watermark is False


def test_un_travail_termine_se_recharge_avec_son_resultat() -> None:
    job = MontageJob(timeline_id="t1", status=MontageJobStatus.SUCCEEDED,
                     video_url="/renders/abc.mp4", step="Terminé")
    montage_store.save_job(job)
    montage_store._JOBS.clear()
    montage_store.rehydrate()

    recharge = montage_store.get_job(job.id)
    assert recharge is not None
    assert recharge.status == MontageJobStatus.SUCCEEDED
    assert recharge.video_url == "/renders/abc.mp4"


def test_un_travail_interrompu_est_marque_echoue_au_redemarrage() -> None:
    """Sans cela, l'interface affiche « rendu en cours » indéfiniment — c'est
    exactement le symptôme signalé avant la mise en place de la persistance."""
    for statut in (MontageJobStatus.RUNNING, MontageJobStatus.QUEUED):
        job = MontageJob(timeline_id="t2", status=statut, step="Plan 3/12")
        montage_store.save_job(job)
        montage_store._JOBS.clear()

        montage_store.rehydrate()

        recharge = montage_store.get_job(job.id)
        assert recharge is not None
        assert recharge.status == MontageJobStatus.FAILED, (
            f"Un travail {statut.value} est resté bloqué après redémarrage.")
        assert recharge.error, "L'échec doit être expliqué à l'utilisateur."


def test_une_entree_illisible_ne_fait_pas_tomber_le_rechargement() -> None:
    """Une seule ligne corrompue ne doit pas empêcher le service de démarrer."""
    db.put("montage_jobs", "corrompu", {"n_importe": "quoi"})
    bon = montage_store.save_job(MontageJob(timeline_id="t3"))

    montage_store.rehydrate()

    assert montage_store.get_job(bon.id) is not None
    assert montage_store.get_job("corrompu") is None

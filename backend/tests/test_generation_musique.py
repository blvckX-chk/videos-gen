"""Génération musicale via la passerelle (option payante).

La passerelle est simulée avec les formats de réponse de sa documentation
(https://tchavi.com/fr/docs/music-generation et /docs/jobs) : 202 + id, puis
`pending` / `processing` / `completed` (output.audio_url) / `failed`.
Un vrai appel facturé est fait à part, pas dans la suite automatique.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.music import generation as gen
from app.music import licence
from app.tchavi import client as tchavi


@pytest.fixture
def morceau(tmp_path: Path) -> bytes:
    f = tmp_path / "m.wav"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=330:duration=3",
                    str(f)], capture_output=True, check=True)
    return f.read_bytes()


@pytest.fixture
def passerelle(monkeypatch, morceau):
    """Passerelle simulée ; `etats` fixe la suite des réponses de GET /jobs/:id."""
    appels = {"generer": [], "job": 0}
    etats = [
        {"id": "j1", "status": "processing", "tchavi": {"credits_used": 329.242}},
        {"id": "j1", "status": "completed", "output": {"audio_url": "https://cdn.exemple/j1.wav"},
         "tchavi": {"credits_used": 329.242}},
    ]

    async def generer(prompt, *, instrumental=True, model=None):
        appels["generer"].append({"prompt": prompt, "instrumental": instrumental, "model": model})
        return {"id": "j1", "object": "music.generation", "status": "pending",
                "model": model, "tchavi": {"credits_used": 329.242, "credits_remaining": 4821.5}}

    async def job(job_id):
        i = min(appels["job"], len(etats) - 1)
        appels["job"] += 1
        return etats[i]

    async def telecharger(url):
        return morceau

    monkeypatch.setattr(tchavi, "generer_musique", generer)
    monkeypatch.setattr(tchavi, "job", job)
    monkeypatch.setattr(tchavi, "telecharger", telecharger)
    monkeypatch.setattr(gen, "_INTERVALLES", (0,))
    return appels, etats


async def test_un_morceau_genere_entre_dans_la_mediatheque_avec_sa_provenance(passerelle) -> None:
    from app.media import storage as media_store
    appels, _ = passerelle
    job = gen.save(gen.MusicJob(prompt="Afrobeats joyeux, guitare highlife",
                                model="minimax-music-2.6"))

    await gen.executer(job)

    assert job.status == gen.MusicJobStatus.SUCCEEDED, job.error
    assert job.credits_used == pytest.approx(329.242)
    m = media_store.get(job.media_id)
    assert m is not None and m.kind.value == "audio"
    assert m.source == "tchavi"
    assert m.license == gen.LICENCE_GENEREE
    assert "minimax-music-2.6" in (m.author or "")
    assert m.duration and m.duration > 2


async def test_la_musique_est_toujours_instrumentale(passerelle) -> None:
    """Musique de fond : une voix chantée se battrait avec la voix off."""
    appels, _ = passerelle
    await gen.executer(gen.save(gen.MusicJob(prompt="Pop entraînante")))
    assert appels["generer"][0]["instrumental"] is True


async def test_un_echec_distant_est_explique_et_rembourse(passerelle) -> None:
    _, etats = passerelle
    etats[:] = [{"id": "j1", "status": "failed",
                 "error": {"code": "content_policy", "message": "refusé"},
                 "tchavi": {"credits_refunded": 329.242}}]
    job = gen.save(gen.MusicJob(prompt="x" * 10))
    await gen.executer(job)
    assert job.status == gen.MusicJobStatus.FAILED
    assert "content_policy" in job.error and "remboursés" in job.error


async def test_une_attente_trop_longue_echoue_proprement(passerelle, monkeypatch) -> None:
    _, etats = passerelle
    etats[:] = [{"id": "j1", "status": "processing"}]
    monkeypatch.setattr(gen, "_ATTENTE_MAX", 0)
    job = gen.save(gen.MusicJob(prompt="Lent et calme"))
    await gen.executer(job)
    assert job.status == gen.MusicJobStatus.FAILED
    assert "j1" in job.error, "L'identifiant distant doit être donné pour vérifier."


async def test_un_job_termine_sans_audio_echoue(passerelle) -> None:
    _, etats = passerelle
    etats[:] = [{"id": "j1", "status": "completed", "output": {}}]
    job = gen.save(gen.MusicJob(prompt="Sans sortie"))
    await gen.executer(job)
    assert job.status == gen.MusicJobStatus.FAILED and "audio_url" in job.error


def test_un_job_interrompu_par_un_redemarrage_previent_qu_il_a_pu_aboutir() -> None:
    """Le job distant a pu être facturé : on le dit, avec son identifiant."""
    job = gen.save(gen.MusicJob(prompt="Coupé", status=gen.MusicJobStatus.RUNNING,
                                tchavi_job_id="distant-42"))
    gen._JOBS.clear()
    gen.rehydrate()
    relu = gen.get(job.id)
    assert relu.status == gen.MusicJobStatus.FAILED
    assert "distant-42" in relu.error


async def test_une_url_de_sortie_non_https_est_refusee() -> None:
    with pytest.raises(RuntimeError, match="https"):
        await tchavi.telecharger("http://exemple/x.mp3")


# ======================================================= Licence === #
def test_un_morceau_genere_n_exige_pas_de_mention() -> None:
    v = licence.evaluer(gen.LICENCE_GENEREE)
    assert v.statut == "generee"
    assert v.alerte is None and v.attribution is False


# ======================================================== Routes === #
def _client(monkeypatch, *, configure: bool):
    from fastapi.testclient import TestClient

    from app.main import app
    monkeypatch.setattr(tchavi, "is_configured", lambda: configure)

    async def rien(job):
        return None
    monkeypatch.setattr(gen, "executer", rien)
    return TestClient(app)


def test_un_compte_gratuit_ne_peut_pas_generer(monkeypatch) -> None:
    """Chaque morceau coûte des crédits : réservé aux comptes premium."""
    c = _client(monkeypatch, configure=True)
    r = c.post("/api/music/generate", json={"prompt": "Afrobeats"})
    assert r.status_code == 403


def test_l_admin_peut_generer(monkeypatch) -> None:
    import os                       # le secret de test est posé par conftest
    c = _client(monkeypatch, configure=True)
    r = c.post("/api/music/generate", json={"prompt": "Afrobeats"},
               headers={"X-Admin-Secret": os.environ["ADMIN_SECRET"]})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "queued"
    assert c.get(f"/api/music/jobs/{r.json()['id']}").status_code == 200


def test_sans_passerelle_la_generation_est_indisponible(monkeypatch) -> None:
    import os
    c = _client(monkeypatch, configure=False)
    r = c.post("/api/music/generate", json={"prompt": "Afrobeats"},
               headers={"X-Admin-Secret": os.environ["ADMIN_SECRET"]})
    assert r.status_code == 503


def test_le_cout_est_annonce_avant_de_generer(monkeypatch) -> None:
    c = _client(monkeypatch, configure=True)
    info = c.get("/api/music/generation").json()
    assert info["credits_par_morceau"] == pytest.approx(329.242)
    assert "ressemble" in info["avertissement"]

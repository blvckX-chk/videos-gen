"""Porte d'authentification et filigrane non contournable.

C'est le seul endroit à sécuriser pour que le filigrane imposé aux comptes
gratuits et les quotas ne puissent pas être contournés par un simple en-tête
HTTP. Un test rouge ici est une faille, pas une régression esthétique.
"""
from __future__ import annotations

import pytest

from app.config import get_settings
from app.identity.entitlements import (admin_secret_ok, decide_watermark,
                                       effective_tier, effective_watermark,
                                       get_entitlements, resolve_role)
from app.identity.schema import Role

SECRET = "secret-de-test"


@pytest.fixture
def mode_production(monkeypatch) -> None:
    """Secret configuré : admin uniquement sur présentation du secret."""
    monkeypatch.setenv("ADMIN_SECRET", SECRET)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def mode_dev(monkeypatch) -> None:
    """Aucun secret configuré : l'opérateur a un accès total sans réglage."""
    monkeypatch.setenv("ADMIN_SECRET", "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


# ----------------------------------------------- Résolution du rôle (prod) --- #
def test_sans_en_tete_le_role_par_defaut_est_gratuit(mode_production) -> None:
    assert resolve_role() == Role.FREE


def test_l_en_tete_de_role_ne_permet_pas_de_se_promouvoir_admin(
        mode_production) -> None:
    """La faille la plus évidente : `X-Role: admin` sans secret."""
    assert resolve_role("admin") == Role.FREE
    assert resolve_role("ADMIN") == Role.FREE
    assert resolve_role(" Admin ") == Role.FREE


def test_le_bon_secret_donne_admin(mode_production) -> None:
    assert resolve_role(None, SECRET) == Role.ADMIN
    assert resolve_role(None, f"  {SECRET}  ") == Role.ADMIN


def test_un_mauvais_secret_retombe_sur_gratuit(mode_production) -> None:
    for tentative in ("", "   ", "mauvais", SECRET + "x", SECRET[:-1], None):
        assert resolve_role(None, tentative) == Role.FREE, tentative


def test_le_role_premium_reste_selectionnable_par_en_tete(mode_production) -> None:
    assert resolve_role("premium") == Role.PREMIUM
    assert resolve_role("free") == Role.FREE


def test_un_role_inconnu_retombe_sur_gratuit(mode_production) -> None:
    assert resolve_role("superadmin") == Role.FREE


# ------------------------------------------------ Résolution du rôle (dev) --- #
def test_en_mode_dev_l_operateur_est_admin_par_defaut(mode_dev) -> None:
    assert resolve_role() == Role.ADMIN


def test_en_mode_dev_on_peut_simuler_les_autres_roles(mode_dev) -> None:
    assert resolve_role("free") == Role.FREE
    assert resolve_role("premium") == Role.PREMIUM


def test_sans_secret_configure_aucun_secret_n_est_valide(mode_dev) -> None:
    """Un secret vide ne doit jamais être « accepté par défaut »."""
    assert admin_secret_ok("") is False
    assert admin_secret_ok(None) is False
    assert admin_secret_ok("n'importe quoi") is False


# -------------------------------------------------------------- Filigrane --- #
def test_un_compte_gratuit_ne_peut_pas_retirer_le_filigrane() -> None:
    ent = get_entitlements(Role.FREE)
    applique, texte = decide_watermark(ent, requested_remove=True)
    assert applique is True
    assert texte == "blvckUnlimited"


def test_un_compte_gratuit_ne_peut_pas_personnaliser_le_filigrane() -> None:
    ent = get_entitlements(Role.FREE)
    applique, texte = decide_watermark(ent, custom_text="Marque du client")
    assert applique is True
    assert texte == "blvckUnlimited", (
        "Un compte gratuit a pu substituer son propre filigrane.")


@pytest.mark.parametrize("role", [Role.ADMIN, Role.PREMIUM])
def test_admin_et_premium_peuvent_retirer_le_filigrane(role: Role) -> None:
    applique, _ = decide_watermark(get_entitlements(role), requested_remove=True)
    assert applique is False


@pytest.mark.parametrize("role", [Role.ADMIN, Role.PREMIUM])
def test_admin_et_premium_peuvent_personnaliser_le_filigrane(role: Role) -> None:
    applique, texte = decide_watermark(get_entitlements(role),
                                       custom_text="Marque du client")
    assert applique is True and texte == "Marque du client"


def test_par_defaut_le_filigrane_est_applique_meme_pour_un_admin() -> None:
    """Le retrait doit être demandé explicitement, jamais implicite."""
    applique, texte = decide_watermark(get_entitlements(Role.ADMIN))
    assert applique is True and texte == "blvckUnlimited"


def test_filigrane_image_force_pour_un_compte_gratuit() -> None:
    ent = get_entitlements(Role.FREE)
    assert effective_watermark(ent, None) == "blvckUnlimited"
    assert effective_watermark(ent, "Autre chose") == "blvckUnlimited"


def test_filigrane_image_retirable_pour_un_admin() -> None:
    assert effective_watermark(get_entitlements(Role.ADMIN), None) is None


# ------------------------------------------------------------------ Tier --- #
def test_un_compte_gratuit_ne_peut_pas_demander_le_tier_payant() -> None:
    assert effective_tier(get_entitlements(Role.FREE), "premium") == "free"


def test_un_admin_conserve_le_tier_demande() -> None:
    assert effective_tier(get_entitlements(Role.ADMIN), "premium") == "premium"


def test_les_quotas_gratuits_sont_definis() -> None:
    """Rappel : ils sont définis mais pas encore comptés (constat K-12)."""
    ent = get_entitlements(Role.FREE)
    assert ent.daily_quota is not None and ent.daily_quota > 0
    assert ent.batch_allowed is False
    assert get_entitlements(Role.ADMIN).daily_quota is None


# ----------------------------------- Décision au niveau du montage --- #
def test_le_montage_impose_le_filigrane_a_un_role_gratuit() -> None:
    from app.montage.schema import Timeline
    from app.montage.service import _watermark_for

    tl = Timeline(role="free", remove_watermark=True,
                  watermark_text="Pas blvckUnlimited")
    assert _watermark_for(tl) == "blvckUnlimited"


def test_le_montage_honore_le_retrait_pour_un_admin() -> None:
    from app.montage.schema import Timeline
    from app.montage.service import _watermark_for

    assert _watermark_for(Timeline(role="admin", remove_watermark=True)) is None


def test_un_role_absent_ou_inconnu_retombe_sur_le_cas_sur() -> None:
    """Défaut sûr : en cas de doute, le filigrane est appliqué."""
    from app.montage.schema import Timeline
    from app.montage.service import _watermark_for

    assert _watermark_for(Timeline(remove_watermark=True)) == "blvckUnlimited"
    assert _watermark_for(
        Timeline(role="root", remove_watermark=True)) == "blvckUnlimited"

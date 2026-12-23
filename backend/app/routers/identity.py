"""Routes identité : rôle courant, droits, et gestion des chartes de marque."""
from __future__ import annotations

import shutil

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from ..identity import actifs

from ..identity.charters import (
    delete_charte,
    get_charte,
    list_chartes,
    propose_chartes,
    save_charte,
)
from ..identity.deps import current_entitlements
from ..identity.schema import Charte, CharteProposalRequest, Entitlements

router = APIRouter(prefix="/api/identity")


@router.get("/me", response_model=Entitlements)
async def me(ent: Entitlements = Depends(current_entitlements)) -> Entitlements:
    """Rôle courant + droits (résolus depuis X-Role / X-Admin-Secret)."""
    return ent


# ------------------------------------------------------------- Chartes --- #
@router.get("/chartes", response_model=list[Charte])
async def chartes() -> list[Charte]:
    return list_chartes()


@router.get("/chartes/{cid}", response_model=Charte)
async def charte_detail(cid: str) -> Charte:
    c = get_charte(cid)
    if c is None:
        raise HTTPException(404, "Charte introuvable.")
    return c


@router.post("/chartes", response_model=Charte)
async def charte_create(charte: Charte) -> Charte:
    """Enregistre une charte fournie (couleurs, logo, police, ton)."""
    return save_charte(charte)


@router.delete("/chartes/{cid}")
async def charte_delete(cid: str) -> dict:
    if not delete_charte(cid):
        raise HTTPException(404, "Charte introuvable.")
    try:
        shutil.rmtree(actifs.dossier(cid), ignore_errors=True)
    except actifs.ActifInvalide:
        pass
    return {"status": "deleted"}


async def _lire(fichier: UploadFile, plafond: int) -> bytes:
    """Lit l'envoi sans jamais charger plus que le plafond (+1 octet)."""
    contenu = await fichier.read(plafond + 1)
    if len(contenu) > plafond:
        raise HTTPException(413, "Fichier trop lourd.")
    return contenu


@router.post("/chartes/{cid}/logo", response_model=Charte)
async def charte_logo(cid: str, file: UploadFile = File(...)) -> Charte:
    """Logo de la charte : vérifié, rogné, ré-encodé en PNG et rangé localement."""
    c = get_charte(cid)
    if c is None:
        raise HTTPException(404, "Charte introuvable.")
    try:
        url = actifs.enregistrer_logo(cid, await _lire(file, actifs.LOGO_MAX_OCTETS))
    except actifs.ActifInvalide as exc:
        raise HTTPException(422, str(exc)) from exc
    return save_charte(c.model_copy(update={"logo_url": url}))


@router.post("/chartes/{cid}/font", response_model=Charte)
async def charte_police(cid: str, file: UploadFile = File(...)) -> Charte:
    """Police de la charte (TTF/OTF). Son nom de famille est lu dans le fichier
    et remplace celui saisi : c'est le seul que le rendu saura retrouver."""
    c = get_charte(cid)
    if c is None:
        raise HTTPException(404, "Charte introuvable.")
    try:
        contenu = await _lire(file, actifs.POLICE_MAX_OCTETS)
        fichier, famille = actifs.enregistrer_police(cid, contenu)
    except actifs.ActifInvalide as exc:
        raise HTTPException(422, str(exc)) from exc
    return save_charte(c.model_copy(update={"font_file": fichier, "font": famille,
                                            "font_weight": actifs.graisse(contenu)}))


@router.post("/chartes/propose", response_model=list[Charte])
async def charte_propose(req: CharteProposalRequest) -> list[Charte]:
    """Propose 2-3 pistes de charte quand le client n'en a pas.
    Les pistes ne sont PAS persistées tant que l'utilisateur n'en choisit pas
    une (via POST /chartes)."""
    return propose_chartes(req, count=3)

"""Eventos do Cristopher → Calendário da Apple, com a app na NAS.

No Mac a exportação era por AppleScript, no próprio pedido que criava o evento.
Na NAS não há Calendário da Apple nenhum, e por isso nada do que lá se criava (os
blocos do Flow, o gym) chegava ao iPhone. Fica como nos Reminders: **a NAS decide,
o Mac escreve**. O agente pede o plano (`/api/ingest/calendar/plan`), escreve pelo
EventKit (`tools/calendario`) e devolve os ids (`/calendar/applied`).

Só num sentido, como era: o que se importa da Apple continua a ser à mão.

O que vai: os eventos que não se repetem, de `JANELA_DIAS` para trás em diante.
Os recorrentes não — as ocorrências são virtuais, cada uma com o seu "feito", e na
exportação antiga iam como um evento só, o da primeira data. Um evento
sem hora vai como dia inteiro, como ia.

Um evento sem `apple_uid` primeiro procura-se na Apple pelo título e pela hora
antes de se criar: os que vieram de lá pela importação, e os que a exportação
antiga deixou, já existem e não se duplicam. É também isso que torna uma passagem
interrompida inofensiva — o que foi escrito e não chegou à NAS é encontrado na
seguinte.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta
from typing import Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from models import CalendarTombstone, Event

logger = logging.getLogger(__name__)

BIN = os.path.join(os.path.dirname(__file__), "tools", "calendario")
FONTE = BIN + ".swift"

# Um mês para trás: os blocos do Flow de há três semanas também eram para lá ir,
# e ficaram de fora enquanto a NAS não tinha esta ponte.
JANELA_DIAS = 31
MAX_POR_PASSAGEM = 100

# A categoria do Cristopher → o calendário da Apple onde o evento novo fica
# (o mesmo mapa da exportação antiga).
CALENDARIO_DA_CATEGORIA = {"personal": "Casa", "work": "Emprego", "general": "Casa", "gym": "Casa"}


def impressao_do_evento(ev: Event) -> str:
    partes = (ev.title or "", ev.description or "", str(ev.date), ev.start_time or "",
              ev.end_time or "", ev.category or "")
    return hashlib.sha1(json.dumps(partes).encode()).hexdigest()[:16]


def _notas(descricao: Optional[str]) -> str:
    # A importação escreve de onde veio; isso não é uma nota para mandar de volta.
    return "" if (descricao or "").startswith("Importado de:") else (descricao or "")


def _candidatos(db: Session, hoje: date):
    return (db.query(Event)
            .filter(or_(Event.recurrence.is_(None), Event.recurrence == "none"))
            .filter(or_(Event.date >= hoje - timedelta(days=JANELA_DIAS), Event.apple_uid.isnot(None)))
            .order_by(Event.date.desc(), Event.id))


def planeia(db: Session, hoje: Optional[date] = None) -> dict:
    hoje = hoje or date.today()
    upsert = []
    for ev in _candidatos(db, hoje):
        h = impressao_do_evento(ev)
        if h == ev.apple_hash:
            continue
        upsert.append({
            "ref": f"E{ev.id}", "hash": h, "uid": ev.apple_uid,
            "calendar": CALENDARIO_DA_CATEGORIA.get(ev.category or "general", "Casa"),
            "title": ev.title or "", "notes": _notas(ev.description),
            "date": ev.date.isoformat(), "start": ev.start_time, "end": ev.end_time,
        })
        if len(upsert) >= MAX_POR_PASSAGEM:
            break
    apagar = [t.apple_uid for t in db.query(CalendarTombstone).order_by(CalendarTombstone.id)]
    return {"upsert": upsert, "delete": apagar}


def regista_aplicado(db: Session, ops: dict, resultado: dict) -> dict:
    """Guarda os ids que a Apple deu. Um evento só fica em dia se a impressão
    gravada for a que foi enviada — se ele mexeu nele entretanto, vai outra vez."""
    conta = {"criados": 0, "actualizados": 0, "encontrados": 0, "so_leitura": 0, "erros": []}
    res = resultado.get("results") or {}
    for op in ops.get("upsert") or []:
        r = res.get(op["ref"]) or {}
        estado = r.get("status")
        if estado not in ("created", "updated", "adopted", "readonly"):
            if r.get("error"):
                conta["erros"].append(f"{op['title'][:40]}: {r['error']}")
            continue
        try:
            ev = db.get(Event, int(op["ref"][1:]))
        except ValueError:
            continue
        if ev is None:
            # Apagado entre o plano e a escrita: o que ficou na Apple sai na seguinte.
            if r.get("uid") and estado != "readonly":
                marca_apagado(db, r["uid"])
            continue
        ev.apple_uid = r.get("uid") or ev.apple_uid
        ev.apple_hash = op["hash"]
        conta[{"created": "criados", "updated": "actualizados",
               "adopted": "encontrados", "readonly": "so_leitura"}[estado]] += 1
    feitos = set(resultado.get("deleted") or [])
    if feitos:
        db.query(CalendarTombstone).filter(CalendarTombstone.apple_uid.in_(feitos)).delete(synchronize_session=False)
    conta["apagados"] = len(feitos)
    db.commit()
    return conta


def marca_apagado(db: Session, apple_uid: Optional[str]) -> None:
    if not apple_uid:
        return
    # Sem autoflush, a lápide acabada de pôr não aparece na consulta.
    if any(isinstance(o, CalendarTombstone) and o.apple_uid == apple_uid for o in db.new):
        return
    if db.query(CalendarTombstone).filter(CalendarTombstone.apple_uid == apple_uid).first():
        return
    db.add(CalendarTombstone(apple_uid=apple_uid))


def ha_trabalho(db: Session) -> bool:
    plano = planeia(db)
    return bool(plano["upsert"] or plano["delete"])


def resumo(conta: dict) -> str:
    partes = [f"{conta[k]} {t}" for k, t in (("criados", "criados"), ("actualizados", "actualizados"),
                                             ("encontrados", "já lá estavam"), ("apagados", "apagados"))
              if conta.get(k)]
    if conta.get("erros"):
        partes.append(f"{len(conta['erros'])} erros")
    return ", ".join(partes) or "nada a fazer"


# ── o estado da última passagem do agente (em memória, como nos Reminders) ──
_agente: dict = {"quando": None, "ok": True, "detalhe": ""}


def regista_passagem_do_agente(ok: bool, detalhe: str) -> None:
    _agente.update(quando=datetime.now(), ok=ok, detalhe=detalhe)


def estado_do_agente() -> dict:
    return dict(_agente)


# ── do lado do Mac ───────────────────────────────────────────────

class SemAcesso(RuntimeError):
    """O macOS não deu acesso ao Calendário a quem está a correr isto."""


def _compila() -> bool:
    """O binário não vai para o repositório: compila-se à primeira utilização."""
    if os.access(BIN, os.X_OK):
        return True
    if not os.path.exists(FONTE) or not shutil.which("swiftc"):
        return False
    # Com o Info.plist lá dentro: sem a frase de uso, o macOS recusa o acesso ao
    # Calendário sem sequer perguntar a um processo do launchd.
    r = subprocess.run(["swiftc", "-O", "-o", BIN, FONTE, "-Xlinker", "-sectcreate", "-Xlinker", "__TEXT",
                        "-Xlinker", "__info_plist", "-Xlinker", BIN + ".plist"],
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        logger.warning("não consegui compilar a ponte do Calendário: %s", r.stderr[:300])
    return r.returncode == 0


def _corre(comando: str, entrada: Optional[dict] = None, timeout: int = 120) -> dict:
    if sys.platform != "darwin" or not _compila():
        raise RuntimeError("ponte para o Calendário indisponível")
    r = subprocess.run([BIN, comando], input=json.dumps(entrada) if entrada is not None else None,
                       capture_output=True, text=True, timeout=timeout)
    try:
        saida = json.loads(r.stdout or "{}")
    except json.JSONDecodeError:
        raise RuntimeError(f"resposta ilegível ({r.returncode}): {(r.stderr or r.stdout)[:200]}")
    if not saida.get("ok"):
        if r.returncode == 2:
            raise SemAcesso(saida.get("error", "sem acesso"))
        raise RuntimeError(saida.get("error", "erro desconhecido"))
    return saida


def calendarios() -> list[dict]:
    return _corre("calendars")["calendars"]


def aplica(ops: dict) -> dict:
    return _corre("apply", ops)

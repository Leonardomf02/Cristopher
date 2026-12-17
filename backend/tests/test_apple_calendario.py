"""Eventos da NAS → Calendário da Apple: o que vai, quando fica em dia, e o apagar."""
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import apple_calendario as ac
from models import Base, CalendarTombstone, Event


def _sessao():
    tmp = Path(tempfile.mkdtemp()) / "teste.db"
    motor = create_engine(f"sqlite:///{tmp}")
    Base.metadata.create_all(motor)
    return sessionmaker(bind=motor, autoflush=False)()


def test_vai_o_que_nao_se_repete_e_esta_na_janela():
    db = _sessao()
    hoje = date(2026, 10, 16)
    db.add_all([
        Event(id=1, title="📚 Biblioteca", date=hoje, start_time="14:00", end_time="16:10", category="work"),
        Event(id=2, title="Projeto CS", date=hoje, recurrence="weekdays", category="work"),
        Event(id=3, title="Velho", date=hoje - timedelta(days=60), start_time="10:00", end_time="11:00"),
        Event(id=4, title="Jantar", date=hoje + timedelta(days=3), category="personal",
              description="Importado de: Casa"),
    ])
    db.commit()
    ops = ac.planeia(db, hoje)
    assert [o["ref"] for o in ops["upsert"]] == ["E4", "E1"]
    biblioteca = ops["upsert"][1]
    assert (biblioteca["calendar"], biblioteca["start"], biblioteca["end"]) == ("Emprego", "14:00", "16:10")
    assert ops["upsert"][0]["notes"] == ""          # a origem da importação não volta para lá


def test_depois_de_escrito_fica_em_dia_e_uma_edicao_volta_a_enviar():
    db = _sessao()
    hoje = date.today()
    db.add(Event(id=1, title="🏋️ Gym", date=hoje, start_time="10:40", end_time="11:25", category="gym"))
    db.commit()
    ops = ac.planeia(db)
    conta = ac.regista_aplicado(db, ops, {"results": {"E1": {"status": "created", "uid": "U1"}}})
    assert conta["criados"] == 1
    assert ac.planeia(db)["upsert"] == []
    assert db.get(Event, 1).apple_uid == "U1"

    db.get(Event, 1).end_time = "11:30"
    db.commit()
    [op] = ac.planeia(db)["upsert"]
    assert op["uid"] == "U1" and op["end"] == "11:30"


def test_o_que_falhou_volta_e_o_que_so_se_le_nao():
    db = _sessao()
    hoje = date.today()
    db.add_all([Event(id=1, title="Natal", date=hoje), Event(id=2, title="Falha", date=hoje)])
    db.commit()
    ops = ac.planeia(db)
    conta = ac.regista_aplicado(db, ops, {"results": {
        "E1": {"status": "readonly", "uid": "FER"}, "E2": {"status": "error", "error": "x"}}})
    assert conta["so_leitura"] == 1 and len(conta["erros"]) == 1
    assert [o["ref"] for o in ac.planeia(db)["upsert"]] == ["E2"]


def test_apagar_deixa_lapide_ate_a_apple_confirmar():
    db = _sessao()
    ac.marca_apagado(db, "U9")
    ac.marca_apagado(db, "U9")
    ac.marca_apagado(db, None)
    db.commit()
    assert ac.planeia(db)["delete"] == ["U9"]
    ac.regista_aplicado(db, {"upsert": []}, {"results": {}, "deleted": ["U9"]})
    assert db.query(CalendarTombstone).count() == 0


def test_apagado_entre_o_plano_e_a_escrita_sai_da_apple_na_seguinte():
    db = _sessao()
    db.add(Event(id=1, title="X", date=date.today()))
    db.commit()
    ops = ac.planeia(db)
    db.query(Event).delete()
    db.commit()
    ac.regista_aplicado(db, ops, {"results": {"E1": {"status": "created", "uid": "U1"}}})
    assert ac.planeia(db)["delete"] == ["U1"]

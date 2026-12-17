"""Tipo de lista nos Reminders e Notas IA vindas do Mac pela NAS.

Corre sozinho:  python -m pytest tests/test_listas_e_notas.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import Base
from models import CodeProjectNote, ListItem, UserList
from routers import ingest, lists


@pytest.fixture
def db(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/t.db")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def test_lista_simples_nao_entra_nas_sugestoes_do_dia(db):
    trabalho = UserList(name="Work")
    compras = UserList(name="Compras", kind="simples")
    db.add_all([trabalho, compras])
    db.flush()
    db.add_all([ListItem(list_id=trabalho.id, text="Relatório"),
                ListItem(list_id=compras.id, text="Leite")])
    db.commit()

    textos = [i["text"] for i in lists.get_pending_items(db)]
    assert textos == ["Relatório"]


def test_lista_nova_e_de_tarefas_por_omissao(db):
    db.add(UserList(name="Pessoal"))
    db.commit()
    assert db.query(UserList).one().kind == "tarefas"


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(ingest, "_TOKEN", "segredo")


def test_nota_ia_pelo_token_do_agente(db, token):
    r = ingest.ingest_nota_ia(
        ingest.NotaIAIn(project_path="Documents/Projects/IMDB",
                        bullets=["- adicionei filtros", "  ", "corrigi a pesquisa"],
                        note_date=date(2026, 9, 19)),
        db=db, x_ingest_token="segredo")
    assert r["duplicada"] is False
    nota = db.query(CodeProjectNote).one()
    assert nota.project_path == "Documents/Projects/IMDB"
    assert nota.content == "- adicionei filtros\n- corrigi a pesquisa"
    assert nota.note_date == date(2026, 9, 19)
    assert nota.source == "ai"


def test_nota_ia_enviada_duas_vezes_nao_se_repete(db, token):
    payload = ingest.NotaIAIn(project_path="X", bullets=["a"], note_date=date(2026, 10, 1))
    ingest.ingest_nota_ia(payload, db=db, x_ingest_token="segredo")
    r = ingest.ingest_nota_ia(payload, db=db, x_ingest_token="segredo")
    assert r["duplicada"] is True
    assert db.query(CodeProjectNote).count() == 1


def test_nota_ia_sem_token_e_recusada(db, token):
    with pytest.raises(HTTPException) as ex:
        ingest.ingest_nota_ia(ingest.NotaIAIn(project_path="X", bullets=["a"]), db=db, x_ingest_token="errado")
    assert ex.value.status_code == 401


def test_suplemento_marcado_a_uma_hora_e_corrigido_depois(db):
    from datetime import datetime
    from models import Supplement, SupplementLog
    from routers import meals
    db.add(Supplement(name="Creatina"))
    db.commit()
    sid = db.query(Supplement).one().id
    dia = date(2026, 11, 16)
    meals.marcar_suplemento(sid, meals.TomaIn(date=dia, hora="09:30"), db)
    assert db.query(SupplementLog).one().taken_at == datetime(2026, 11, 16, 9, 30)
    meals.marcar_suplemento(sid, meals.TomaIn(date=dia, hora="08:10"), db)
    assert db.query(SupplementLog).count() == 1
    assert db.query(SupplementLog).one().taken_at == datetime(2026, 11, 16, 8, 10)


def test_reordenar_reminders_nao_conta_como_edicao(db):
    """A ordem não vai para a Apple: reordenar não pode mexer no `updated_at`,
    senão ganhava um conflito a uma edição feita no iPhone."""
    from datetime import datetime
    from schemas import UserListReorder
    lst = UserList(name="Lembretes")
    db.add(lst)
    db.flush()
    antes = datetime(2026, 8, 19, 10, 0, 0)
    # os que vêm da Apple nascem todos com a mesma posição
    a, b, c = (ListItem(list_id=lst.id, text=t, position=1, updated_at=antes) for t in "abc")
    db.add_all([a, b, c])
    db.commit()

    lists.reorder_items(lst.id, UserListReorder(ids=[c.id, a.id]), db)
    db.expire_all()

    assert [i.text for i in lists.get_items(lst.id, db)] == ["c", "a", "b"]   # o que ficou de fora vai para o fim
    assert all(i.updated_at == antes for i in db.query(ListItem).all())

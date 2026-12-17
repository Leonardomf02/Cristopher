"""Renovar a autorização do banco, a sessão que não caduca e o diário que marca
o hábito do journaling.

Corre sozinho:  python tests/test_renovar_banco_e_sessao.py
"""
import os
import sys
import time
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import BankAccount, BankConnection, Habit, HabitCompletion
from routers import banking, mood
from schemas import JournalCreate


def _db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    # como o SessionLocal da app: sem autoflush
    return sessionmaker(bind=engine, autoflush=False)()


def test_renovar_reaproveita_as_contas_e_apaga_a_ligacao_velha(monkeypatch=None):
    db = _db()
    inst = "Revolut|PT"
    db.add(BankConnection(id=1, institution_id=inst, institution_name="Revolut",
                          requisition_id="x", status="expirado"))
    db.add_all([
        BankAccount(id=10, connection_id=1, account_id="velho-eur", iban="LT00000000000013",
                    currency="EUR", balance=2.0),
        BankAccount(id=11, connection_id=1, account_id="velho-pln", iban="LT00000000000013",
                    currency="PLN", balance=0.0),
    ])
    db.add(BankConnection(id=2, institution_id=inst, institution_name="Revolut",
                          requisition_id="y", status="pendente"))
    db.commit()

    sessao = {"session_id": "s2", "valid_until": "2027-06-01T00:00:00Z", "accounts": [
        {"uid": "novo-eur", "name": "conta", "iban": "LT00000000000013", "currency": "EUR"},
        {"uid": "novo-pln", "name": "conta", "iban": "LT00000000000013", "currency": "PLN"},
    ]}
    orig = (banking.ob.confirma_ligacao, banking.ob.saldo, banking.sincronizar)
    banking.ob.confirma_ligacao = lambda code: sessao
    banking.ob.saldo = lambda uid: 5.0
    banking.sincronizar = lambda **kw: {"results": []}
    try:
        r = banking.concluir(2, banking.Conclusao(code="abc"), db)
    finally:
        banking.ob.confirma_ligacao, banking.ob.saldo, banking.sincronizar = orig

    assert r["status"] == "ligado" and r["new"] == 0
    ligacoes = db.query(BankConnection).all()
    assert [l.id for l in ligacoes] == [2] and ligacoes[0].status == "ligado"
    contas = {c.id: c for c in db.query(BankAccount).all()}
    assert set(contas) == {10, 11}
    assert contas[10].account_id == "novo-eur" and contas[10].connection_id == 2
    assert contas[11].account_id == "novo-pln" and contas[11].connection_id == 2


def test_regresso_usa_o_endereco_como_esta_registado():
    orig = banking.ob.aplicacao
    banking.ob.aplicacao = lambda: {"redirect_urls": ["https://NASEXEMPLO.myqnapcloud.com:8443/expenses"]}
    try:
        assert banking._regresso("https://nasexemplo.myqnapcloud.com:8443/expenses") \
            == "https://NASEXEMPLO.myqnapcloud.com:8443/expenses"
        assert banking._regresso("") == banking.REDIRECT_PADRAO
    finally:
        banking.ob.aplicacao = orig


def test_escrever_no_diario_marca_o_habito_do_journaling():
    db = _db()
    db.add_all([Habit(id=1, name="Jornaling daily", active=True),
                Habit(id=2, name="Gym", active=True)])
    db.commit()
    hoje = date.today()
    mood.create_or_update_journal(JournalCreate(date=hoje, content="   "), db)
    assert db.query(HabitCompletion).count() == 0          # vazio não conta
    mood.create_or_update_journal(JournalCreate(date=hoje, content="dia bom"), db)
    mood.create_or_update_journal(JournalCreate(date=hoje, content="dia bom, editado"), db)
    feitos = db.query(HabitCompletion).all()
    assert [(c.habit_id, c.date) for c in feitos] == [(1, hoje)]


def test_sessao_por_cookie_e_renovada():
    import jwt
    os.environ["CRISTOPHER_PASSWORD"] = "segredo"
    os.environ["JWT_SECRET"] = "x" * 32
    import importlib
    import auth
    importlib.reload(auth)
    try:
        from fastapi import Depends, FastAPI
        from fastapi.testclient import TestClient
        app = FastAPI()
        app.include_router(auth.router)

        @app.get("/api/x", dependencies=[Depends(auth.require_auth)])
        def x():
            return {"ok": True}

        c = TestClient(app, base_url="https://teste")
        assert c.get("/api/x").status_code == 401
        assert c.get("/api/auth/status").json()["authenticated"] is False
        r = c.post("/api/auth/login", json={"password": "segredo"})
        assert r.status_code == 200 and auth.COOKIE in r.cookies
        # só com o cookie, sem cabeçalho: o Safari pode ter apagado o localStorage
        assert c.get("/api/x").status_code == 200
        assert c.get("/api/auth/status").json()["authenticated"] is True

        velho = jwt.encode({"sub": "owner", "iat": int(time.time()) - 3 * 86400,
                            "exp": int(time.time()) + 86400}, "x" * 32, algorithm="HS256")
        c.cookies.clear()
        r = c.get("/api/x", headers={"Authorization": f"Bearer {velho}"})
        assert r.status_code == 200
        novo = r.headers.get("X-Cristopher-Token")
        assert novo and jwt.decode(novo, "x" * 32, algorithms=["HS256"])["exp"] > time.time() + 300 * 86400
    finally:
        os.environ.pop("CRISTOPHER_PASSWORD", None)
        os.environ.pop("JWT_SECRET", None)
        importlib.reload(auth)


if __name__ == "__main__":
    for nome, f in list(globals().items()):
        if nome.startswith("test_"):
            f()
            print("ok", nome)

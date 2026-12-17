"""Autenticação single-user para expor o Cristopher na internet.

Modelo: uma password (env CRISTOPHER_PASSWORD) → JWT Bearer. Se a password não
estiver definida (dev local / Tailscale), a auth fica DESLIGADA e tudo passa —
assim o uso local continua sem fricção. Em produção, basta definir a password.
"""
import hmac
import os
import time

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel

_PASSWORD = os.getenv("CRISTOPHER_PASSWORD", "")
_SECRET = os.getenv("JWT_SECRET", "dev-insecure-change-me")
_ALGO = "HS256"
# Num computador onde já entrou, não se volta a pedir a password: a sessão dura
# o máximo que os browsers deixam guardar um cookie (400 dias) e renova-se
# sozinha uma vez por dia enquanto ele usar a app. Com 30 dias e sem renovar,
# pedia-a outra vez todos os meses.
_EXPIRE_DAYS = 400
_RENOVA_S = 86400
COOKIE = "cristopher_sessao"

# Com password, o segredo por omissão está escrito neste repositório público:
# qualquer pessoa assinava um token válido. Mais vale não arrancar.
if _PASSWORD and _SECRET == "dev-insecure-change-me":
    raise RuntimeError("CRISTOPHER_PASSWORD definida sem JWT_SECRET (gerar com: openssl rand -hex 32)")

# Uma password só e a app na internet: sem travão é tentar até acertar. Atrás do
# reverse proxy da NAS todos os pedidos chegam do mesmo endereço, por isso o
# travão é global — no pior caso é ele próprio que espera 15 minutos.
_JANELA_S = 15 * 60
_MAX_FALHAS = 10
_falhas: list[float] = []


def auth_required() -> bool:
    """Auth só está ativa quando há uma password definida."""
    return bool(_PASSWORD)


def create_token() -> str:
    agora = int(time.time())
    payload = {"sub": "owner", "iat": agora, "exp": agora + _EXPIRE_DAYS * 86400}
    return jwt.encode(payload, _SECRET, algorithm=_ALGO)


def _https(request: Request) -> bool:
    return (request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
            or request.headers.get("origin", "").startswith("https://"))


def poe_cookie(response: Response, request: Request, token: str) -> None:
    """O token vai também num cookie HttpOnly: o Safari apaga o `localStorage`
    de um site ao fim de 7 dias sem o abrir, mas não um cookie posto pelo
    servidor — e era aí que a sessão se perdia."""
    response.set_cookie(COOKIE, token, max_age=_EXPIRE_DAYS * 86400, httponly=True,
                        samesite="strict", secure=_https(request), path="/")


_bearer = HTTPBearer(auto_error=False)


def _token_valido(request: Request, creds: HTTPAuthorizationCredentials | None) -> dict | None:
    candidatos = [creds.credentials] if creds else []
    if request.cookies.get(COOKIE):
        candidatos.append(request.cookies[COOKIE])
    for t in candidatos:
        try:
            return jwt.decode(t, _SECRET, algorithms=[_ALGO])
        except jwt.PyJWTError:
            continue
    return None


def require_auth(request: Request, response: Response,
                 creds: HTTPAuthorizationCredentials | None = Depends(_bearer)):
    """Dependency aplicada a todos os routers protegidos."""
    if not auth_required():
        return
    dados = _token_valido(request, creds)
    if dados is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Não autenticado")
    # Renovar a sessão enquanto é usada: quem abre a app nunca chega ao fim
    # dos 400 dias. Vai no cookie e no cabeçalho (o frontend guarda-o).
    if time.time() - dados.get("iat", 0) > _RENOVA_S:
        novo = create_token()
        poe_cookie(response, request, novo)
        response.headers["X-Cristopher-Token"] = novo


# ── Router de login ──────────────────────────────────────────────

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    password: str


@router.get("/status")
def auth_status(request: Request, creds: HTTPAuthorizationCredentials | None = Depends(_bearer)):
    return {"auth_required": auth_required(),
            "authenticated": not auth_required() or _token_valido(request, creds) is not None}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response):
    if not auth_required():
        return {"access_token": "", "token_type": "bearer", "auth_required": False}
    agora = time.time()
    _falhas[:] = [t for t in _falhas if agora - t < _JANELA_S]
    if len(_falhas) >= _MAX_FALHAS:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Demasiadas tentativas — espera 15 minutos")
    # em bytes: com str, um carácter fora do ASCII rebentava o compare_digest
    if not hmac.compare_digest(body.password.encode(), _PASSWORD.encode()):
        _falhas.append(agora)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Password errada")
    token = create_token()
    poe_cookie(response, request, token)
    return {"access_token": token, "token_type": "bearer"}

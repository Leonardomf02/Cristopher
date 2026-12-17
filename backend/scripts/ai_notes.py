#!/usr/bin/env python3
"""Entrega das Notas IA — usado por `log_ai_note.sh` e `process_pending_ai_notes.sh`.

Com a app na NAS, o backend do Mac já não corre e o resto da app pede sessão:
durante semanas todas as notas foram parar a `ai-notes-pending.md` em cada
projecto. A entrega tenta, por esta ordem:

1. o backend local (`CRISTOPHER_BACKEND`, por omissão localhost:8001), se estiver
   a correr;
2. a NAS, por `/api/ingest/ai-notes`, com o URL e o token do agente do Mac
   (`CRISTOPHER_CLOUD_URL` / `INGEST_TOKEN` no ambiente, ou lidos do LaunchAgent
   do agente).

Só a biblioteca padrão: corre com o python3 do sistema, fora do venv.

    ai_notes.py send <project_path>   (bullets no stdin; sai 0 se entregou)
    ai_notes.py flush [pasta ...]     (despeja os ai-notes-pending.md que encontrar)
"""
import json
import os
import plistlib
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

LOCAL = os.environ.get("CRISTOPHER_BACKEND", "http://localhost:8001").rstrip("/")
PLIST_AGENTE = Path.home() / "Library/LaunchAgents/com.cristopher.agent.plist"
PASTAS = [Path.home() / p for p in ("Documents/Projects", "Documents/Uni", "IdeaProjects")]
FICHEIRO = "ai-notes-pending.md"


def _nas() -> tuple[str, str]:
    url = os.environ.get("CRISTOPHER_CLOUD_URL", "")
    token = os.environ.get("INGEST_TOKEN", "")
    if not (url and token) and PLIST_AGENTE.exists():
        try:
            env = plistlib.loads(PLIST_AGENTE.read_bytes()).get("EnvironmentVariables", {})
            url = url or env.get("CRISTOPHER_CLOUD_URL", "")
            token = token or env.get("INGEST_TOKEN", "")
        except Exception:
            pass
    return url.rstrip("/"), token


def _post(url: str, corpo: dict, headers: dict | None = None, timeout: float = 5) -> bool:
    req = urllib.request.Request(url, data=json.dumps(corpo).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return 200 <= r.status < 300
    except Exception:
        return False


def entrega(project_path: str, bullets: list[str], dia: date | None = None) -> bool:
    bullets = [b.strip().lstrip("- ").strip() for b in bullets if b.strip()]
    if not bullets:
        return True
    corpo = {"bullets": bullets}
    if dia:
        corpo["note_date"] = dia.isoformat()

    q = urllib.parse.urlencode({"project_path": project_path})
    if _post(f"{LOCAL}/api/code-activity/project/notes/from-bullets?{q}", corpo, timeout=3):
        return True

    url, token = _nas()
    if url and token:
        return _post(f"{url}/api/ingest/ai-notes", {**corpo, "project_path": project_path},
                     {"X-Ingest-Token": token}, timeout=8)
    return False


# ── A fila ────────────────────────────────────────────────────────
# Cada bloco: "## <timestamp> — <project_path>", bullets "- …", e "---" a fechar.

_CABECALHO = re.compile(r"^##\s+(\S+)\s+[—-]\s+(.+)$")


def _blocos(texto: str) -> list[str]:
    return [b.strip() for b in re.split(r"^---\s*$", texto, flags=re.M) if b.strip()]


def _le_bloco(bloco: str) -> tuple[str, date | None, list[str]] | None:
    linhas = bloco.splitlines()
    m = next((_CABECALHO.match(l) for l in linhas if l.startswith("##")), None)
    if not m:
        return None
    try:
        dia = date.fromisoformat(m.group(1)[:10])
    except ValueError:
        dia = None
    bullets = [l.strip()[1:].strip() for l in linhas if l.strip().startswith("-")]
    return m.group(2).strip(), dia, [b for b in bullets if b]


def _no_git(f: Path) -> bool:
    r = subprocess.run(["git", "-C", str(f.parent), "ls-files", "--error-unmatch", f.name],
                       capture_output=True)
    return r.returncode == 0


def despeja(f: Path) -> tuple[int, int]:
    """Envia os blocos de um ficheiro. O que falhou fica lá; o que passou sai."""
    ficam, ok = [], 0
    for bloco in _blocos(f.read_text()):
        lido = _le_bloco(bloco)
        if lido is None:
            ficam.append(bloco)
            continue
        projecto, dia, bullets = lido
        if entrega(projecto, bullets, dia):
            ok += 1
        else:
            ficam.append(bloco)
    if ficam:
        f.write_text("".join(f"\n{b}\n\n---\n" for b in ficam))
    elif _no_git(f):
        f.write_text("")            # está no repositório: fica vazio, não desaparece
    else:
        f.unlink()
    return ok, len(ficam)


def _encontra(pastas: list[Path]) -> list[Path]:
    achados = []
    for pasta in pastas:
        if not pasta.is_dir():
            continue
        for raiz, dirs, ficheiros in os.walk(pasta):
            dirs[:] = [d for d in dirs if d not in {"node_modules", "venv", ".venv", ".git", "target", "dist", "build"}]
            if FICHEIRO in ficheiros:
                achados.append(Path(raiz) / FICHEIRO)
    return achados


def main() -> int:
    if len(sys.argv) >= 3 and sys.argv[1] == "send":
        return 0 if entrega(sys.argv[2], sys.stdin.read().splitlines()) else 1

    if len(sys.argv) >= 2 and sys.argv[1] == "flush":
        pastas = [Path(p).expanduser() for p in sys.argv[2:]] or PASTAS
        ficheiros = [f for f in _encontra(pastas) if f.read_text().strip()]
        if not ficheiros:
            print("✅ sem notas pendentes")
            return 0
        falhas = 0
        for f in ficheiros:
            ok, ficou = despeja(f)
            falhas += ficou
            print(f"  {'✓' if not ficou else '✗'} {f.parent}: {ok} enviada(s)"
                  + (f", {ficou} ficaram no ficheiro" if ficou else ""))
        return 0 if falhas == 0 else 2

    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main())

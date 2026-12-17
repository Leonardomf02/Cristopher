#!/bin/bash
# Regista uma Nota IA do Cristopher.
#
# Uso:
#   echo -e "bullet 1\nbullet 2" | log_ai_note.sh
#   log_ai_note.sh "bullet 1" "bullet 2" "bullet 3"
#
# Comportamento:
# - No Mac: POST ao backend local se estiver a correr, senão à NAS (token do
#   agente do Mac). Ver ai_notes.py.
# - Em GitHub Codespace ($CODESPACES=true) ou se ninguém responde:
#   anexa as notas a `ai-notes-pending.md` no root do repo, faz commit + push.
#   Quando voltares ao Mac, corres `process_pending_ai_notes.sh` para
#   processar e esvaziar o ficheiro.
#
# Silencioso em caso de falha — nunca bloqueia o flow do assistente.
set -e

REPO_ROOT="$(git -C "$(pwd)" rev-parse --show-toplevel 2>/dev/null || true)"
HOME_PREFIX="$HOME/"

cwd=$(pwd)
case "$cwd" in
  "$HOME_PREFIX"*) project_path="${cwd#$HOME_PREFIX}" ;;
  *) project_path="$(basename "$cwd")" ;;
esac

# ── recolhe os bullets (args ou stdin) ────────────────────────────
if [ "$#" -gt 0 ]; then
  bullets_input=$(printf '%s\n' "$@")
else
  bullets_input=$(cat)
fi
[ -z "$bullets_input" ] && exit 0

# ── Modo 1: Codespace → fila no repo ──────────────────────────────
is_codespace=0
if [ "${CODESPACES:-}" = "true" ] || [ -n "${CODESPACE_NAME:-}" ]; then
  is_codespace=1
fi

# Fora do Codespace: backend local se estiver a correr, senão a NAS pelo token
# do agente do Mac (ver ai_notes.py). Só se nenhum responder vai para a fila.
if [ "$is_codespace" -eq 0 ]; then
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  if printf '%s\n' "$bullets_input" | python3 "$SCRIPT_DIR/ai_notes.py" send "$project_path" 2>/dev/null; then
    exit 0
  fi
fi

# ── Modo 2: fila em ai-notes-pending.md no repo ───────────────────
[ -z "$REPO_ROOT" ] && exit 0  # não estamos num repo, desistir

PENDING_FILE="$REPO_ROOT/ai-notes-pending.md"
TIMESTAMP=$(date -u +"%Y-%m-%dT%H:%M:%SZ")

{
  printf '\n## %s — %s\n\n' "$TIMESTAMP" "$project_path"
  printf '%s\n' "$bullets_input" | sed -E 's/^[[:space:]]*-?[[:space:]]*//; s/^/- /'
  printf '\n---\n'
} >> "$PENDING_FILE"

# Em Codespace tenta também fazer commit + push para o Mac ver mais tarde.
# (Em Mac local não fazemos isso — apenas anexamos. O utilizador faz commit
# explícito quando quiser.)
if [ "$is_codespace" -eq 1 ] && command -v git >/dev/null 2>&1; then
  cd "$REPO_ROOT" || exit 0
  git add ai-notes-pending.md 2>/dev/null || true
  if ! git diff --cached --quiet 2>/dev/null; then
    git -c user.email="${GIT_AUTHOR_EMAIL:-codespace@cristopher.local}" \
        -c user.name="${GIT_AUTHOR_NAME:-Codespace}" \
        commit -q -m "ai-note: $project_path @ $TIMESTAMP" 2>/dev/null || true
    git push -q 2>/dev/null || true
  fi
fi

exit 0

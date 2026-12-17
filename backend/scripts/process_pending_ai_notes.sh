#!/bin/bash
# Despeja as Notas IA que ficaram em fila (`ai-notes-pending.md`) em todos os
# projectos — Codespace, ou dias em que nem o backend local nem a NAS
# responderam — e regista-as na app com a data original.
#
# Uso:
#   ./backend/scripts/process_pending_ai_notes.sh            # ~/Documents/Projects, ~/Documents/Uni, ~/IdeaProjects
#   ./backend/scripts/process_pending_ai_notes.sh <pasta>…   # só estas
#
# O que foi entregue sai do ficheiro; o que falhou fica lá para a próxima.
# Um ficheiro que fique vazio é apagado, ou esvaziado se estiver no git.
# Não faz commit em nenhum repositório.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$SCRIPT_DIR/ai_notes.py" flush "$@"

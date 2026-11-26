#!/usr/bin/env bash
# ============================================================================
# trocar-anunciante.sh — Automação de Anunciantes do Achou Placa
# Integra data/anunciantes.json, ads-config.js, painel_anuncios.py e Git Push
# para deploy automático na Cloudflare Pages (achouplaca.com.br).
# ============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PAINEL_PY="${SCRIPT_DIR}/painel_anuncios.py"

if ! command -v python3 >/dev/null 2>&1; then
  echo "❌ Erro: python3 não encontrado no sistema." >&2
  exit 1
fi

if [[ ! -f "${PAINEL_PY}" ]]; then
  echo "❌ Erro: arquivo ${PAINEL_PY} não encontrado." >&2
  exit 1
fi

mostrar_ajuda() {
  cat <<'EOF'
📢 Achou Placa — Gestor de Anunciantes no Terminal

Uso:
  ./trocar-anunciante.sh listar                         Lista anunciantes, status, validade e link ?preview=
  ./trocar-anunciante.sh ativar <slug> [--no-push]      Ativa apenas este anunciante e publica via Git Push
  ./trocar-anunciante.sh adicionar-ativo <slug> [--no-push]
                                                        Ativa em modo rodízio (junto com os ativos) e publica
  ./trocar-anunciante.sh desativar <slug> [--no-push]   Desativa este anunciante e publica
  ./trocar-anunciante.sh preview <slug>                 Exibe link ?preview= e mensagem pronta pro WhatsApp
  ./trocar-anunciante.sh cadastrar                      Abre o assistente guiado para cadastrar novo cliente
  ./trocar-anunciante.sh menu                           Abre o menu interativo completo no terminal
  ./trocar-anunciante.sh sincronizar                    Regera ads-config.js a partir de data/anunciantes.json
  ./trocar-anunciante.sh ajuda                          Exibe esta ajuda

Exemplos:
  ./trocar-anunciante.sh listar
  ./trocar-anunciante.sh ativar patos-moto-pecas
  ./trocar-anunciante.sh adicionar-ativo socorro-moto-express
  ./trocar-anunciante.sh ativar chaveiro-enigma --no-push
EOF
}

COMANDO="${1:-menu}"

case "${COMANDO}" in
  -h|--help|help|ajuda)
    mostrar_ajuda
    exit 0
    ;;
  listar|ls)
    exec python3 "${PAINEL_PY}" listar
    ;;
  ativar)
    if [[ $# -lt 2 ]]; then
      echo "❌ Informe o slug do anunciante. Exemplo: ./trocar-anunciante.sh ativar patos-moto-pecas" >&2
      echo "💡 Use './trocar-anunciante.sh listar' para ver os slugs disponíveis." >&2
      exit 1
    fi
    shift
    exec python3 "${PAINEL_PY}" ativar "$@"
    ;;
  adicionar-ativo|rodizio)
    if [[ $# -lt 2 ]]; then
      echo "❌ Informe o slug do anunciante. Exemplo: ./trocar-anunciante.sh adicionar-ativo socorro-moto-express" >&2
      echo "💡 Use './trocar-anunciante.sh listar' para ver os slugs disponíveis." >&2
      exit 1
    fi
    shift
    exec python3 "${PAINEL_PY}" adicionar-ativo "$@"
    ;;
  desativar)
    if [[ $# -lt 2 ]]; then
      echo "❌ Informe o slug do anunciante. Exemplo: ./trocar-anunciante.sh desativar patos-moto-pecas" >&2
      exit 1
    fi
    shift
    exec python3 "${PAINEL_PY}" desativar "$@"
    ;;
  preview|demo)
    if [[ $# -lt 2 ]]; then
      echo "❌ Informe o slug do anunciante. Exemplo: ./trocar-anunciante.sh preview patos-moto-pecas" >&2
      exit 1
    fi
    shift
    exec python3 "${PAINEL_PY}" preview "$@"
    ;;
  cadastrar|novo|add)
    exec python3 "${PAINEL_PY}" cadastrar
    ;;
  sincronizar|sync)
    exec python3 "${PAINEL_PY}" sincronizar
    ;;
  menu|painel)
    exec python3 "${PAINEL_PY}" menu
    ;;
  *)
    echo "❌ Comando desconhecido: '${COMANDO}'" >&2
    echo "" >&2
    mostrar_ajuda >&2
    exit 1
    ;;
esac

#!/usr/bin/env python3
"""
Painel & CLI de Gestão de Anunciantes — Achou Placa (achouplaca.com.br)

Gerencia o catálogo centralizado em data/anunciantes.json, sincroniza
automaticamente o ads-config.js e publica alterações na Cloudflare Pages via Git.

Uso via CLI (ou através de ./trocar-anunciante.sh):
  python3 painel_anuncios.py                           # Menu interativo no terminal
  python3 painel_anuncios.py listar                    # Lista anunciantes, validade e links ?preview=
  python3 painel_anuncios.py ativar <slug>             # Ativa apenas este anunciante e faz deploy
  python3 painel_anuncios.py adicionar-ativo <slug>    # Ativa em modo rodízio e faz deploy
  python3 painel_anuncios.py desativar <slug>          # Desativa anunciante e faz deploy
  python3 painel_anuncios.py preview <slug>            # Mostra link ?preview= e texto pro WhatsApp
  python3 painel_anuncios.py cadastrar                 # Assistente interativo de cadastro
  python3 painel_anuncios.py sincronizar               # Regera ads-config.js a partir do JSON
"""

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
import urllib.parse
import urllib.request
from html import unescape

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(SCRIPT_DIR, "data")
DATA_FILE = os.path.join(DATA_DIR, "anunciantes.json")
ADS_CONFIG_FILE = os.path.join(SCRIPT_DIR, "ads-config.js")
LOGOS_DIR = os.path.join(SCRIPT_DIR, "assets", "logos")

DEFAULT_SITE_URL = "https://achouplaca.com.br"
DEFAULT_ADMIN_WHATSAPP = "5534999999999"
DEFAULT_ADMIN_NAME = "Equipe Comercial Achou Placa"
DEFAULT_RODIZIO_SEGUNDOS = 8


# ============================================================================
# Cores ANSI no Terminal
# ============================================================================
USE_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


class C:
    RESET = "\033[0m" if USE_COLOR else ""
    BOLD = "\033[1m" if USE_COLOR else ""
    DIM = "\033[2m" if USE_COLOR else ""
    RED = "\033[91m" if USE_COLOR else ""
    GREEN = "\033[92m" if USE_COLOR else ""
    YELLOW = "\033[93m" if USE_COLOR else ""
    BLUE = "\033[94m" if USE_COLOR else ""
    MAGENTA = "\033[95m" if USE_COLOR else ""
    CYAN = "\033[96m" if USE_COLOR else ""


# ============================================================================
# Utilitários de Normalização e Validação
# ============================================================================
def normalizar_slug(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", sem_acento.lower()).strip("-")
    return slug


def normalizar_whatsapp(raw: str) -> str:
    digitos = re.sub(r"\D", "", raw or "")
    if not digitos:
        return ""
    if len(digitos) in (10, 11) and not digitos.startswith("55"):
        digitos = "55" + digitos
    return digitos


def formatar_whatsapp_exibicao(numero: str) -> str:
    d = re.sub(r"\D", "", numero or "")
    if len(d) == 13 and d.startswith("55"):
        return f"+55 ({d[2:4]}) {d[4:9]}-{d[9:]}"
    if len(d) == 12 and d.startswith("55"):
        return f"+55 ({d[2:4]}) {d[4:8]}-{d[8:]}"
    return numero or "—"


def normalizar_instagram(raw: str) -> str:
    valor = (raw or "").strip()
    if not valor:
        return ""
    if re.match(r"^https?://", valor, re.IGNORECASE):
        return valor
    handle = valor.lstrip("@").strip().strip("/")
    return f"@{handle}" if handle else ""


def normalizar_data(raw: str):
    """Aceita YYYY-MM-DD ou DD/MM/YYYY. Retorna YYYY-MM-DD, '' se vazio, ou None se inválida."""
    valor = (raw or "").strip()
    if not valor:
        return ""
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            dt = datetime.datetime.strptime(valor, fmt).date()
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def status_validade(validade_str: str):
    """Retorna (texto_legivel, cor_ansi) para a data de validade do contrato."""
    if not validade_str:
        return ("Sem validade definida", C.DIM)
    try:
        dt = datetime.datetime.strptime(validade_str.strip(), "%Y-%m-%d").date()
    except ValueError:
        return (validade_str, C.DIM)

    hoje = datetime.date.today()
    dias = (dt - hoje).days
    data_br = dt.strftime("%d/%m/%Y")

    if dias < 0:
        return (f"VENCIDO há {abs(dias)} dia(s) ({data_br})", C.RED)
    if dias == 0:
        return (f"Vence HOJE ({data_br})", C.YELLOW)
    if dias <= 15:
        return (f"Vence em {dias} dia(s) ({data_br})", C.YELLOW)
    return (f"Válido até {data_br} ({dias}d)", C.GREEN)


def obter_site_url(catalogo: dict) -> str:
    return (catalogo.get("siteUrl") or DEFAULT_SITE_URL).rstrip("/")


def gerar_link_preview(catalogo: dict, slug: str) -> str:
    return f"{obter_site_url(catalogo)}/?preview={urllib.parse.quote(slug)}"


def encontrar_anunciante(catalogo: dict, slug: str):
    alvo = (slug or "").strip().lower()
    for item in catalogo.get("anunciantes", []):
        if str(item.get("slug", "")).strip().lower() == alvo:
            return item
    return None


# ============================================================================
# Persistência (data/anunciantes.json + sincronização com ads-config.js)
# ============================================================================
def garantir_catalogo_padrao() -> dict:
    return {
        "siteUrl": DEFAULT_SITE_URL,
        "adminWhatsApp": DEFAULT_ADMIN_WHATSAPP,
        "adminName": DEFAULT_ADMIN_NAME,
        "rodizioSegundos": DEFAULT_RODIZIO_SEGUNDOS,
        "anunciantes": [],
    }


def carregar_catalogo() -> dict:
    if not os.path.exists(DATA_FILE):
        return garantir_catalogo_padrao()
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        dados = json.load(f)
    if not isinstance(dados, dict):
        raise ValueError("Estrutura inválida em data/anunciantes.json.")
    dados.setdefault("siteUrl", DEFAULT_SITE_URL)
    dados.setdefault("adminWhatsApp", DEFAULT_ADMIN_WHATSAPP)
    dados.setdefault("adminName", DEFAULT_ADMIN_NAME)
    dados.setdefault("rodizioSegundos", DEFAULT_RODIZIO_SEGUNDOS)
    dados.setdefault("anunciantes", [])
    return dados


def sincronizar_ads_config(catalogo: dict) -> None:
    """Gera ads-config.js sincronizado com data/anunciantes.json (preload síncrono e fallback offline)."""
    payload_json = json.dumps(catalogo, ensure_ascii=False, indent=2)
    payload_json = payload_json.replace("</script", "<\\/script")

    conteudo_js = (
        "/**\n"
        " * Configuração de Anunciantes - Achou Placa (achouplaca.com.br)\n"
        " * ARQUIVO SINCRONIZADO AUTOMATICAMENTE a partir de data/anunciantes.json.\n"
        " * Gerencie seus anunciantes usando ./trocar-anunciante.sh ou python3 painel_anuncios.py\n"
        " */\n\n"
        f"window.ADS_CONFIG = {payload_json};\n"
    )

    with open(ADS_CONFIG_FILE, "w", encoding="utf-8") as f:
        f.write(conteudo_js)


def salvar_catalogo(catalogo: dict) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(catalogo, f, ensure_ascii=False, indent=2)
        f.write("\n")
    sincronizar_ads_config(catalogo)


# ============================================================================
# Importação Automática do Google Maps (mantida e integrada ao fluxo CLI)
# ============================================================================
def extrair_dados_google(url_maps: str) -> dict:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
    }

    req = urllib.request.Request(url_maps, headers=headers)
    with urllib.request.urlopen(req, timeout=12) as response:
        html = response.read().decode("utf-8", errors="ignore")
        url_final = response.geturl()

    dados = {
        "nome": "",
        "avaliacao": "",
        "endereco": "",
        "whatsapp": "",
        "googleMapsUrl": url_final,
    }

    match_place = re.search(r"/place/([^/@]+)", url_final)
    if match_place:
        dados["nome"] = urllib.parse.unquote_plus(match_place.group(1)).strip()

    if not dados["nome"] or dados["nome"].lower() in ("google maps", "maps"):
        match_title = re.search(r'<meta property="og:title" content="([^"]+)"', html)
        if match_title:
            t = unescape(match_title.group(1)).split("·")[0].replace("- Google Maps", "").strip()
            if t and t.lower() not in ("google maps", "maps"):
                dados["nome"] = t

    match_rating = re.search(
        r"([0-9],[0-9])\s*(?:★|estrelas).*?([0-9\.]+)\s*(?:avaliações|comentários|classificações)",
        html,
        re.IGNORECASE,
    )
    if match_rating:
        dados["avaliacao"] = f"{match_rating.group(1)} ★★★★★ ({match_rating.group(2)} avaliações no Google)"
    else:
        match_simples = re.search(r"([0-9],[0-9])\s*(?:★|estrelas)", html, re.IGNORECASE)
        if match_simples:
            dados["avaliacao"] = f"{match_simples.group(1)} ★★★★★ no Google"

    match_desc = re.search(r'<meta property="og:description" content="([^"]+)"', html)
    if match_desc:
        desc_text = unescape(match_desc.group(1))
        partes = [p.strip() for p in desc_text.split("·") if p.strip()]
        if len(partes) > 1:
            dados["endereco"] = partes[-1]
        elif partes and not partes[0].startswith("★"):
            dados["endereco"] = partes[0]

    match_tel = re.search(
        r"(\+?55\s?\(?[1-9]{2}\)?\s?9?[0-9]{4}[-\s]?[0-9]{4}|\(?[1-9]{2}\)?\s?[2-9][0-9]{3}[-\s]?[0-9]{4})",
        html,
    )
    if match_tel:
        dados["whatsapp"] = normalizar_whatsapp(match_tel.group(1))

    return dados


# ============================================================================
# Automação Git -> GitHub -> Cloudflare Pages
# ============================================================================
def publicar_git(mensagem_commit: str, no_push: bool = False) -> bool:
    arquivos_para_add = ["data/anunciantes.json", "ads-config.js"]
    if os.path.isdir(LOGOS_DIR):
        arquivos_para_add.append("assets/logos")

    try:
        subprocess.run(
            ["git", "add", "--", *arquivos_para_add],
            cwd=SCRIPT_DIR,
            check=True,
            capture_output=True,
            text=True,
        )

        diff_check = subprocess.run(
            ["git", "diff", "--cached", "--quiet"],
            cwd=SCRIPT_DIR,
        )
        tem_alteracoes = diff_check.returncode != 0

        if tem_alteracoes:
            print(f"{C.CYAN}📦 Criando commit:{C.RESET} {mensagem_commit}")
            subprocess.run(
                ["git", "commit", "-m", mensagem_commit],
                cwd=SCRIPT_DIR,
                check=True,
            )
        else:
            print(f"{C.DIM}ℹ️  Nenhuma nova alteração nos arquivos de anúncios para commitar.{C.RESET}")

        if no_push:
            print(f"{C.YELLOW}⏸️  Modo --no-push ativo: alterações salvas localmente sem envio ao GitHub.{C.RESET}")
            return True

        # Verifica se há commits pendentes para push mesmo quando não houve novo commit
        if not tem_alteracoes:
            ahead = subprocess.run(
                ["git", "rev-list", "--count", "@{u}..HEAD"],
                cwd=SCRIPT_DIR,
                capture_output=True,
                text=True,
            )
            if ahead.returncode == 0 and ahead.stdout.strip() == "0":
                print(f"{C.GREEN}✅ Repositório remoto já está atualizado.{C.RESET}")
                return True

        print(f"{C.CYAN}🚀 Enviando para o GitHub (deploy automático na Cloudflare Pages)...{C.RESET}")
        subprocess.run(["git", "push"], cwd=SCRIPT_DIR, check=True)
        print(f"{C.GREEN}✅ Publicado com sucesso! A Cloudflare Pages atualizará o site em instantes.{C.RESET}")
        return True

    except subprocess.CalledProcessError as err:
        print(f"{C.RED}❌ Erro ao executar Git:{C.RESET} {err}", file=sys.stderr)
        if err.stderr:
            print(err.stderr.strip(), file=sys.stderr)
        print(
            f"{C.YELLOW}💡 Os arquivos locais foram atualizados. Verifique sua conexão/autenticação Git e rode 'git push'.{C.RESET}",
            file=sys.stderr,
        )
        return False


# ============================================================================
# Comandos Principais (CLI)
# ============================================================================
def cmd_listar() -> int:
    catalogo = carregar_catalogo()
    anunciantes = catalogo.get("anunciantes", [])
    ativos = [a for a in anunciantes if a.get("ativo")]

    print()
    print(f"{C.BOLD}{C.CYAN}═══════════════════════════════════════════════════════════════════════{C.RESET}")
    print(f"{C.BOLD}  📢 CATÁLOGO DE ANUNCIANTES — {obter_site_url(catalogo)}{C.RESET}")
    print(f"{C.BOLD}{C.CYAN}═══════════════════════════════════════════════════════════════════════{C.RESET}")

    if not anunciantes:
        print(f"\n  {C.YELLOW}Nenhum anunciante cadastrado ainda.{C.RESET}")
        print(f"  Use {C.BOLD}./trocar-anunciante.sh cadastrar{C.RESET} para adicionar o primeiro.\n")
        return 0

    if len(ativos) == 0:
        resumo_modo = f"{C.RED}NENHUM ATIVO{C.RESET}"
    elif len(ativos) == 1:
        resumo_modo = f"{C.GREEN}ANUNCIANTE ÚNICO ({ativos[0]['slug']}){C.RESET}"
    else:
        slugs_ativos = ", ".join(a["slug"] for a in ativos)
        resumo_modo = f"{C.MAGENTA}MODO RODÍZIO ({len(ativos)} ativos: {slugs_ativos}){C.RESET}"

    print(f"  Total cadastrados: {C.BOLD}{len(anunciantes)}{C.RESET}  |  Status do site: {resumo_modo}")
    print(f"{C.DIM}───────────────────────────────────────────────────────────────────────{C.RESET}")

    for idx, ad in enumerate(anunciantes, start=1):
        slug = ad.get("slug", "")
        nome = ad.get("nome", "Sem nome")
        cat = ad.get("categoria") or "Sem categoria"
        ativo = bool(ad.get("ativo"))
        val_txt, val_cor = status_validade(ad.get("validadeContrato") or "")
        preview_url = gerar_link_preview(catalogo, slug)

        badge = f"{C.GREEN}{C.BOLD}🟢 ATIVO  {C.RESET}" if ativo else f"{C.DIM}⚪ inativo{C.RESET}"
        wpp = formatar_whatsapp_exibicao(ad.get("whatsapp", ""))
        ig = ad.get("instagram") or "—"
        logo_info = ad.get("logoUrl") or "sem logo (layout automático)"

        print(f"  {C.BOLD}{idx:02d}.{C.RESET} {badge}  {C.BOLD}{nome}{C.RESET}  {C.CYAN}[{slug}]{C.RESET}")
        print(f"      Categoria : {cat}  |  WhatsApp: {wpp}  |  Instagram: {ig}")
        print(f"      Validade  : {val_cor}{val_txt}{C.RESET}  |  Logo: {C.DIM}{logo_info}{C.RESET}")
        print(f"      Preview   : {C.BLUE}{preview_url}{C.RESET}")
        if idx < len(anunciantes):
            print(f"  {C.DIM}· · · · · · · · · · · · · · · · · · · · · · · · · · · · · · · · · · ·{C.RESET}")

    print(f"{C.DIM}───────────────────────────────────────────────────────────────────────{C.RESET}")
    print(f"  {C.DIM}Comandos rápidos:{C.RESET}")
    print(f"    ./trocar-anunciante.sh ativar <slug>           {C.DIM}# Ativa só este e publica{C.RESET}")
    print(f"    ./trocar-anunciante.sh adicionar-ativo <slug>  {C.DIM}# Soma ao rodízio e publica{C.RESET}")
    print(f"    ./trocar-anunciante.sh cadastrar               {C.DIM}# Cadastra novo anunciante{C.RESET}")
    print()
    return 0


def mostrar_slugs_disponiveis(catalogo: dict) -> None:
    slugs = [a.get("slug", "") for a in catalogo.get("anunciantes", [])]
    if slugs:
        print(f"Slugs disponíveis: {', '.join(slugs)}", file=sys.stderr)
    else:
        print("Nenhum anunciante cadastrado em data/anunciantes.json.", file=sys.stderr)


def cmd_ativar(slug: str, no_push: bool = False) -> int:
    catalogo = carregar_catalogo()
    alvo = encontrar_anunciante(catalogo, slug)
    if not alvo:
        print(f"{C.RED}❌ Anunciante '{slug}' não encontrado.{C.RESET}", file=sys.stderr)
        mostrar_slugs_disponiveis(catalogo)
        return 1

    for ad in catalogo["anunciantes"]:
        ad["ativo"] = ad["slug"] == alvo["slug"]

    salvar_catalogo(catalogo)
    print(f"{C.GREEN}⭐ Anunciante único ativado:{C.RESET} {C.BOLD}{alvo['nome']}{C.RESET} ({alvo['slug']})")
    print(f"{C.DIM}   Todos os demais anunciantes foram desativados.{C.RESET}")

    ok = publicar_git(f"ads: ativa anunciante {alvo['nome']} ({alvo['slug']})", no_push=no_push)
    print(f"   🌐 Site ao vivo : {obter_site_url(catalogo)}")
    print(f"   👁️  Link preview : {gerar_link_preview(catalogo, alvo['slug'])}")
    return 0 if ok else 1


def cmd_adicionar_ativo(slug: str, no_push: bool = False) -> int:
    catalogo = carregar_catalogo()
    alvo = encontrar_anunciante(catalogo, slug)
    if not alvo:
        print(f"{C.RED}❌ Anunciante '{slug}' não encontrado.{C.RESET}", file=sys.stderr)
        mostrar_slugs_disponiveis(catalogo)
        return 1

    alvo["ativo"] = True
    salvar_catalogo(catalogo)

    ativos = [a for a in catalogo["anunciantes"] if a.get("ativo")]
    print(f"{C.GREEN}🔄 Anunciante adicionado aos ativos:{C.RESET} {C.BOLD}{alvo['nome']}{C.RESET} ({alvo['slug']})")
    if len(ativos) > 1:
        nomes = ", ".join(f"{a['nome']} [{a['slug']}]" for a in ativos)
        print(f"{C.MAGENTA}   Modo rodízio ativo ({len(ativos)} anunciantes a cada {catalogo.get('rodizioSegundos', 8)}s):{C.RESET} {nomes}")
    else:
        print(f"{C.DIM}   Atualmente há 1 anunciante ativo.{C.RESET}")

    ok = publicar_git(f"ads: adiciona {alvo['nome']} ({alvo['slug']}) ao rodizio", no_push=no_push)
    print(f"   🌐 Site ao vivo : {obter_site_url(catalogo)}")
    print(f"   👁️  Link preview : {gerar_link_preview(catalogo, alvo['slug'])}")
    return 0 if ok else 1


def cmd_desativar(slug: str, no_push: bool = False) -> int:
    catalogo = carregar_catalogo()
    alvo = encontrar_anunciante(catalogo, slug)
    if not alvo:
        print(f"{C.RED}❌ Anunciante '{slug}' não encontrado.{C.RESET}", file=sys.stderr)
        mostrar_slugs_disponiveis(catalogo)
        return 1

    alvo["ativo"] = False
    salvar_catalogo(catalogo)

    ativos = [a for a in catalogo["anunciantes"] if a.get("ativo")]
    print(f"{C.YELLOW}⏸️  Anunciante desativado:{C.RESET} {C.BOLD}{alvo['nome']}{C.RESET} ({alvo['slug']})")
    if not ativos:
        print(f"{C.YELLOW}⚠️  Atenção: nenhum anunciante está ativo no momento (o banner do topo ficará oculto).{C.RESET}")
    else:
        print(f"   Permanecem ativos ({len(ativos)}): {', '.join(a['slug'] for a in ativos)}")

    ok = publicar_git(f"ads: desativa anunciante {alvo['nome']} ({alvo['slug']})", no_push=no_push)
    return 0 if ok else 1


def cmd_preview(slug: str) -> int:
    catalogo = carregar_catalogo()
    alvo = encontrar_anunciante(catalogo, slug)
    if not alvo:
        print(f"{C.RED}❌ Anunciante '{slug}' não encontrado.{C.RESET}", file=sys.stderr)
        mostrar_slugs_disponiveis(catalogo)
        return 1

    link = gerar_link_preview(catalogo, alvo["slug"])
    msg_venda = (
        f"Olá! Montei uma demonstração ao vivo de como o anúncio da *{alvo['nome']}* "
        f"ficaria no topo do *Achou Placa* (site acessado diariamente por motoristas e motociclistas da região).\n\n"
        f"Veja como ficou no celular clicando aqui:\n{link}\n\n"
        f"O botão do WhatsApp já vai direto para vocês! O que achou?"
    )

    print()
    print(f"{C.BOLD}{C.CYAN}👁️  MODO DEMONSTRAÇÃO — {alvo['nome']} [{alvo['slug']}]{C.RESET}")
    print(f"{C.DIM}───────────────────────────────────────────────────────────────────────{C.RESET}")
    print(f"  {C.BOLD}Link pronto para copiar:{C.RESET}")
    print(f"  {C.GREEN}{link}{C.RESET}\n")
    print(f"  {C.BOLD}Sugestão de mensagem para WhatsApp:{C.RESET}")
    for linha in msg_venda.splitlines():
        print(f"  {C.DIM}│{C.RESET} {linha}")
    print(f"{C.DIM}───────────────────────────────────────────────────────────────────────{C.RESET}")
    print(f"  {C.DIM}Lembrete: para o link funcionar online em achouplaca.com.br, o cadastro precisa estar publicado (git push).{C.RESET}\n")
    return 0


def cmd_sincronizar() -> int:
    catalogo = carregar_catalogo()
    sincronizar_ads_config(catalogo)
    print(f"{C.GREEN}✅ ads-config.js sincronizado com sucesso a partir de data/anunciantes.json ({len(catalogo['anunciantes'])} anunciantes).{C.RESET}")
    return 0


# ============================================================================
# Fluxos Interativos no Terminal (Cadastro, Edição, Remoção e Menu Principal)
# ============================================================================
def perguntar(label: str, padrao: str = "", obrigatorio: bool = False) -> str:
    while True:
        sufixo = f" [{C.DIM}{padrao}{C.RESET}]" if padrao else ""
        try:
            resposta = input(f"  {label}{sufixo}: ").strip()
        except EOFError:
            print()
            return padrao

        if not resposta:
            resposta = padrao
        if obrigatorio and not resposta:
            print(f"  {C.RED}⚠️  Este campo é obrigatório.{C.RESET}")
            continue
        return resposta


def processar_logo_interativo(slug: str, logo_atual: str = "") -> str:
    """Aceita URL externa, caminho relativo em assets/logos/ ou arquivo local para copiar automaticamente."""
    entrada = perguntar(
        "Logo (URL, caminho em assets/logos/ ou arquivo local p/ copiar — Enter para deixar sem logo)",
        padrao=logo_atual,
    )
    if not entrada:
        return ""
    if entrada == "-":
        return ""
    if re.match(r"^https?://", entrada, re.IGNORECASE):
        return entrada

    # Se já for caminho relativo dentro do projeto
    caminho_rel = os.path.join(SCRIPT_DIR, entrada)
    if os.path.isfile(caminho_rel):
        return os.path.relpath(caminho_rel, SCRIPT_DIR).replace("\\", "/")

    # Se for um arquivo local fora do projeto, copia para assets/logos/<slug>.<ext>
    expandido = os.path.expanduser(entrada)
    if os.path.isfile(expandido):
        ext = os.path.splitext(expandido)[1].lower() or ".png"
        os.makedirs(LOGOS_DIR, exist_ok=True)
        destino_nome = f"{slug}{ext}"
        destino = os.path.join(LOGOS_DIR, destino_nome)
        shutil.copy2(expandido, destino)
        rel = f"assets/logos/{destino_nome}"
        print(f"  {C.GREEN}🖼️  Logo copiada automaticamente para {rel}{C.RESET}")
        return rel

    print(f"  {C.YELLOW}⚠️  Arquivo '{entrada}' não encontrado localmente; salvando o caminho informado como está.{C.RESET}")
    return entrada


def fluxo_cadastrar_interativo() -> int:
    catalogo = carregar_catalogo()

    print()
    print(f"{C.BOLD}{C.GREEN}➕ CADASTRAR NOVO ANUNCIANTE{C.RESET}")
    print(f"{C.DIM}───────────────────────────────────────────────────────────────────────{C.RESET}")
    print(f"  {C.DIM}Campos opcionais podem ficar em branco (aperte Enter para pular).{C.RESET}")
    print(f"  {C.DIM}O layout do site oculta automaticamente qualquer campo vazio.{C.RESET}\n")

    pre = {"nome": "", "avaliacao": "", "endereco": "", "whatsapp": "", "googleMapsUrl": ""}

    maps_url = perguntar("Link do Google Maps da empresa (opcional — preenche dados automático)")
    if maps_url:
        print(f"  {C.CYAN}🔍 Consultando dados públicos do Google Maps...{C.RESET}")
        try:
            pre = extrair_dados_google(maps_url)
            print(f"  {C.GREEN}✅ Dados extraídos! Confira ou ajuste os campos abaixo.{C.RESET}\n")
        except Exception as err:
            print(f"  {C.YELLOW}⚠️  Não foi possível importar automaticamente ({err}). Continuando manual.{C.RESET}")
            pre["googleMapsUrl"] = maps_url

    nome = perguntar("Nome da empresa *", padrao=pre["nome"], obrigatorio=True)

    slug_sugerido = normalizar_slug(nome) or "anunciante"
    while True:
        slug_raw = perguntar("Slug único (usado na URL ?preview=SLUG e nos comandos)", padrao=slug_sugerido, obrigatorio=True)
        slug = normalizar_slug(slug_raw)
        if not slug:
            print(f"  {C.RED}⚠️  Slug inválido. Use apenas letras, números e hífen.{C.RESET}")
            continue
        if encontrar_anunciante(catalogo, slug):
            print(f"  {C.RED}⚠️  Já existe um anunciante com o slug '{slug}'. Escolha outro.{C.RESET}")
            slug_sugerido = f"{slug}-2"
            continue
        break

    categoria = perguntar("Categoria * (ex: Moto Peças, Oficina, Chaveiro 24h, Borracharia)", obrigatorio=True)
    slogan = perguntar("Slogan / descrição curta dos serviços")

    while True:
        wpp_raw = perguntar("WhatsApp comercial com DDD (ex: 34999998888 — vazio se não usar)", padrao=pre["whatsapp"])
        whatsapp = normalizar_whatsapp(wpp_raw)
        if wpp_raw and len(whatsapp) < 12:
            print(f"  {C.YELLOW}⚠️  Número parece curto ({whatsapp}). Inclua DDD (ex: 34999998888).{C.RESET}")
            continue
        break

    msg_padrao = f"Olá, {nome}! Vi seu anúncio no site Achou Placa e gostaria de mais informações."
    mensagem_whatsapp = perguntar("Mensagem automática do WhatsApp", padrao=msg_padrao) if whatsapp else ""
    cta_texto = perguntar("Texto do botão de ação (CTA)", padrao="Chamar no WhatsApp")

    endereco = perguntar("Endereço físico (opcional)", padrao=pre["endereco"])
    google_maps_url = perguntar("Link Google Maps / Rota (opcional)", padrao=pre["googleMapsUrl"])
    horario = perguntar("Horário de funcionamento (ex: Seg a Sex 08h às 18h • Sáb 08h às 13h)")
    instagram = normalizar_instagram(perguntar("Instagram (ex: @suaempresa — opcional)"))
    logo_url = processar_logo_interativo(slug)

    padrao_validade = (datetime.date.today() + datetime.timedelta(days=30)).strftime("%Y-%m-%d")
    while True:
        val_raw = perguntar("Validade do contrato (DD/MM/AAAA ou AAAA-MM-DD — Enter para +30 dias, '-' p/ sem validade)", padrao=padrao_validade)
        if val_raw == "-":
            validade = ""
            break
        validade = normalizar_data(val_raw)
        if validade is None:
            print(f"  {C.RED}⚠️  Data inválida. Use DD/MM/AAAA (ex: 31/12/2026) ou AAAA-MM-DD.{C.RESET}")
            continue
        break

    print(f"\n  {C.DIM}--- Personalização opcional (aperte Enter para manter padrão) ---{C.RESET}")
    tema = perguntar("Tema visual (padrao / moto / enigma)", padrao="moto" if "moto" in (categoria + " " + nome).lower() else "padrao").lower()
    if tema not in ("padrao", "moto", "enigma"):
        tema = "padrao"
    icone = perguntar("Ícone emoji (usado se não houver logo)", padrao="🏍️" if tema == "moto" else "📢")
    tag = perguntar("Selo de destaque curto (ex: 24 HORAS, Desconto p/ Motoboys)")
    avaliacao = perguntar("Avaliação Google (ex: 4,9 ★★★★★ (120 avaliações))", padrao=pre["avaliacao"])
    servicos_raw = perguntar("Lista de serviços separados por ponto-e-vírgula ';' (opcional)")
    servicos = [s.strip() for s in servicos_raw.split(";") if s.strip()] if servicos_raw else []
    tel_fixo_texto = perguntar("Telefone fixo para exibição (ex: (34) 3825-0000 — opcional)")
    tel_fixo = ("+" + normalizar_whatsapp(tel_fixo_texto)) if tel_fixo_texto else ""

    print(f"\n  {C.BOLD}Como deseja ativar '{nome}' agora?{C.RESET}")
    print("    [1] Salvar INATIVO (recomendado para gerar link ?preview= e mostrar ao cliente primeiro)")
    print("    [2] Ativar como ANUNCIANTE ÚNICO (substitui o ativo atual)")
    print("    [3] Ativar em MODO RODÍZIO (soma aos ativos atuais)")
    modo = perguntar("Escolha", padrao="1")

    ativo = False
    if modo == "2":
        for ad in catalogo["anunciantes"]:
            ad["ativo"] = False
        ativo = True
    elif modo == "3":
        ativo = True

    novo_anunciante = {
        "slug": slug,
        "ativo": ativo,
        "nome": nome,
        "categoria": categoria,
        "slogan": slogan,
        "logoUrl": logo_url,
        "endereco": endereco,
        "googleMapsUrl": google_maps_url,
        "horarioFuncionamento": horario,
        "whatsapp": whatsapp,
        "mensagemWhatsapp": mensagem_whatsapp,
        "instagram": instagram,
        "ctaTexto": cta_texto,
        "validadeContrato": validade,
        "tema": tema,
        "icone": icone,
        "tag": tag,
        "telefoneFixo": tel_fixo,
        "telefoneFixoTexto": tel_fixo_texto,
        "avaliacao": avaliacao,
        "servicos": servicos,
    }

    catalogo["anunciantes"].append(novo_anunciante)
    salvar_catalogo(catalogo)

    preview_url = gerar_link_preview(catalogo, slug)
    print(f"\n  {C.GREEN}✅ Anunciante '{nome}' [{slug}] salvo em data/anunciantes.json e ads-config.js!{C.RESET}")
    print(f"  👁️  Link de demonstração: {C.CYAN}{preview_url}{C.RESET}")

    publicar = perguntar("Publicar agora na Cloudflare via Git (git add/commit/push)? (s/N)", padrao="s").lower()
    if publicar in ("s", "sim", "y", "yes"):
        publicar_git(f"ads: cadastra anunciante {nome} ({slug})", no_push=False)
    else:
        print(f"  {C.DIM}Salvo apenas localmente. Quando quiser publicar, rode './trocar-anunciante.sh ativar {slug}' ou faça git push.{C.RESET}")

    return 0


def fluxo_editar_interativo() -> int:
    catalogo = carregar_catalogo()
    if not catalogo["anunciantes"]:
        print(f"  {C.YELLOW}Nenhum anunciante cadastrado para editar.{C.RESET}")
        return 0

    cmd_listar()
    slug = perguntar("Digite o slug do anunciante que deseja editar (Enter para cancelar)")
    if not slug:
        return 0

    alvo = encontrar_anunciante(catalogo, slug)
    if not alvo:
        print(f"  {C.RED}❌ Slug '{slug}' não encontrado.{C.RESET}")
        return 1

    print(f"\n  {C.BOLD}✏️  Editando: {alvo['nome']} [{alvo['slug']}]{C.RESET}")
    print(f"  {C.DIM}(Aperte Enter para manter o valor atual, ou digite '-' para limpar um campo opcional){C.RESET}\n")

    def editar_campo(label, chave, normalizador=None, obrigatorio=False):
        atual = str(alvo.get(chave) or "")
        resp = perguntar(label, padrao=atual, obrigatorio=obrigatorio)
        if resp == "-" and not obrigatorio:
            alvo[chave] = ""
        else:
            alvo[chave] = normalizador(resp) if normalizador else resp

    editar_campo("Nome", "nome", obrigatorio=True)
    editar_campo("Categoria", "categoria", obrigatorio=True)
    editar_campo("Slogan", "slogan")
    editar_campo("WhatsApp", "whatsapp", normalizador=normalizar_whatsapp)
    editar_campo("Mensagem WhatsApp", "mensagemWhatsapp")
    editar_campo("Texto do botão (CTA)", "ctaTexto")
    editar_campo("Endereço", "endereco")
    editar_campo("Google Maps URL", "googleMapsUrl")
    editar_campo("Horário de funcionamento", "horarioFuncionamento")
    editar_campo("Instagram", "instagram", normalizador=normalizar_instagram)

    novo_logo = processar_logo_interativo(alvo["slug"], str(alvo.get("logoUrl") or ""))
    alvo["logoUrl"] = novo_logo

    while True:
        atual_val = str(alvo.get("validadeContrato") or "")
        resp_val = perguntar("Validade do contrato (DD/MM/AAAA ou AAAA-MM-DD, '-' limpa)", padrao=atual_val)
        if resp_val == "-":
            alvo["validadeContrato"] = ""
            break
        norm = normalizar_data(resp_val)
        if norm is None:
            print(f"  {C.RED}⚠️  Data inválida.{C.RESET}")
            continue
        alvo["validadeContrato"] = norm
        break

    editar_campo("Tema (padrao / moto / enigma)", "tema", normalizador=lambda s: s.lower() if s.lower() in ("padrao", "moto", "enigma") else "padrao")
    editar_campo("Ícone emoji", "icone")
    editar_campo("Selo/Tag", "tag")
    editar_campo("Avaliação Google", "avaliacao")

    serv_atual = "; ".join(alvo.get("servicos") or [])
    serv_resp = perguntar("Serviços separados por ';' ('-' limpa)", padrao=serv_atual)
    if serv_resp == "-":
        alvo["servicos"] = []
    else:
        alvo["servicos"] = [s.strip() for s in serv_resp.split(";") if s.strip()]

    salvar_catalogo(catalogo)
    print(f"\n  {C.GREEN}✅ Anunciante '{alvo['nome']}' atualizado com sucesso!{C.RESET}")

    publicar = perguntar("Publicar alterações na Cloudflare via Git agora? (s/N)", padrao="s").lower()
    if publicar in ("s", "sim", "y", "yes"):
        publicar_git(f"ads: atualiza anunciante {alvo['nome']} ({alvo['slug']})", no_push=False)
    return 0


def fluxo_remover_interativo() -> int:
    catalogo = carregar_catalogo()
    if not catalogo["anunciantes"]:
        print(f"  {C.YELLOW}Nenhum anunciante cadastrado.{C.RESET}")
        return 0

    cmd_listar()
    slug = perguntar("Digite o slug do anunciante que deseja REMOVER (Enter para cancelar)")
    if not slug:
        return 0

    alvo = encontrar_anunciante(catalogo, slug)
    if not alvo:
        print(f"  {C.RED}❌ Slug '{slug}' não encontrado.{C.RESET}")
        return 1

    conf = perguntar(f"Confirma remover '{alvo['nome']}' [{alvo['slug']}]? Digite SIM para confirmar")
    if conf.upper() != "SIM":
        print(f"  {C.DIM}Operação cancelada.{C.RESET}")
        return 0

    catalogo["anunciantes"] = [a for a in catalogo["anunciantes"] if a["slug"] != alvo["slug"]]
    salvar_catalogo(catalogo)
    print(f"  {C.GREEN}🗑️  Anunciante '{alvo['nome']}' removido.{C.RESET}")

    publicar = perguntar("Publicar remoção na Cloudflare via Git agora? (s/N)", padrao="s").lower()
    if publicar in ("s", "sim", "y", "yes"):
        publicar_git(f"ads: remove anunciante {alvo['nome']} ({alvo['slug']})", no_push=False)
    return 0


def menu_interativo() -> int:
    while True:
        catalogo = carregar_catalogo()
        anunciantes = catalogo.get("anunciantes", [])
        ativos = [a for a in anunciantes if a.get("ativo")]

        print()
        print(f"{C.BOLD}{C.CYAN}╔══════════════════════════════════════════════════════════════════╗{C.RESET}")
        print(f"{C.BOLD}{C.CYAN}║       📢 PAINEL DE ANUNCIANTES — ACHOU PLACA (TERMINAL)          ║{C.RESET}")
        print(f"{C.BOLD}{C.CYAN}╚══════════════════════════════════════════════════════════════════╝{C.RESET}")
        if ativos:
            ativos_str = ", ".join(f"{a['nome']} [{a['slug']}]" for a in ativos)
            modo = "RODÍZIO" if len(ativos) > 1 else "ÚNICO"
            print(f"  {C.GREEN}● No ar ({modo}):{C.RESET} {ativos_str}")
        else:
            print(f"  {C.YELLOW}○ No ar: Nenhum anunciante ativo{C.RESET}")
        print(f"  {C.DIM}Total no catálogo: {len(anunciantes)} | Site: {obter_site_url(catalogo)}{C.RESET}")
        print()
        print("  [1] 📋 Listar todos os anunciantes (status, validade e ?preview=)")
        print("  [2] ➕ Cadastrar novo anunciante (guiado + importação Google Maps)")
        print("  [3] ⭐ Ativar anunciante único (troca o patrocinador e faz deploy)")
        print("  [4] 🔄 Adicionar anunciante ao rodízio (multi-anunciantes + deploy)")
        print("  [5] ⏸️  Desativar um anunciante (+ deploy)")
        print("  [6] ✏️  Editar anunciante existente")
        print("  [7] 👁️  Gerar link de demonstração (?preview=) + mensagem WhatsApp")
        print("  [8] 🗑️  Remover anunciante")
        print("  [9] 🚀 Publicar alterações pendentes no GitHub/Cloudflare")
        print("  [0] 🚪 Sair")
        print()

        try:
            opcao = input(f"  {C.BOLD}Escolha uma opção:{C.RESET} ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n  Até logo!")
            return 0

        if opcao == "1":
            cmd_listar()
        elif opcao == "2":
            fluxo_cadastrar_interativo()
        elif opcao == "3":
            cmd_listar()
            slug = perguntar("Slug para ATIVAR como único (Enter para voltar)")
            if slug:
                cmd_ativar(slug)
        elif opcao == "4":
            cmd_listar()
            slug = perguntar("Slug para ADICIONAR ao rodízio (Enter para voltar)")
            if slug:
                cmd_adicionar_ativo(slug)
        elif opcao == "5":
            cmd_listar()
            slug = perguntar("Slug para DESATIVAR (Enter para voltar)")
            if slug:
                cmd_desativar(slug)
        elif opcao == "6":
            fluxo_editar_interativo()
        elif opcao == "7":
            cmd_listar()
            slug = perguntar("Slug para gerar link de demonstração (Enter para voltar)")
            if slug:
                cmd_preview(slug)
        elif opcao == "8":
            fluxo_remover_interativo()
        elif opcao == "9":
            cmd_sincronizar()
            msg = perguntar("Mensagem do commit", padrao="ads: atualiza catalogo de anunciantes")
            publicar_git(msg, no_push=False)
        elif opcao == "0":
            print(f"\n  {C.DIM}Saindo do painel. Boas vendas! 🚀{C.RESET}\n")
            return 0
        else:
            print(f"  {C.RED}Opção inválida. Escolha um número de 0 a 9.{C.RESET}")


# ============================================================================
# Ponto de Entrada (CLI + Menu)
# ============================================================================
def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="painel_anuncios.py",
        description="Gerenciador de anunciantes do Achou Placa (achouplaca.com.br).",
    )
    sub = parser.add_subparsers(dest="comando")

    sub.add_parser("menu", help="Abre o menu interativo no terminal (padrão)")
    sub.add_parser("listar", help="Lista anunciantes, status, validade e link ?preview=")
    sub.add_parser("cadastrar", help="Abre o assistente interativo de cadastro")
    sub.add_parser("sincronizar", help="Regera ads-config.js a partir de data/anunciantes.json")

    p_ativar = sub.add_parser("ativar", help="Ativa apenas este anunciante e faz deploy")
    p_ativar.add_argument("slug", help="Slug do anunciante")
    p_ativar.add_argument("--no-push", action="store_true", help="Salva e commita localmente sem fazer git push")

    p_add = sub.add_parser("adicionar-ativo", help="Ativa em modo rodízio e faz deploy")
    p_add.add_argument("slug", help="Slug do anunciante")
    p_add.add_argument("--no-push", action="store_true", help="Salva e commita localmente sem fazer git push")

    p_desativar = sub.add_parser("desativar", help="Desativa um anunciante e faz deploy")
    p_desativar.add_argument("slug", help="Slug do anunciante")
    p_desativar.add_argument("--no-push", action="store_true", help="Salva e commita localmente sem fazer git push")

    p_prev = sub.add_parser("preview", help="Exibe link ?preview= e mensagem de venda pro WhatsApp")
    p_prev.add_argument("slug", help="Slug do anunciante")

    return parser


def main(argv=None) -> int:
    parser = construir_parser()
    args = parser.parse_args(argv)

    if not args.comando or args.comando == "menu":
        return menu_interativo()
    if args.comando == "listar":
        return cmd_listar()
    if args.comando == "cadastrar":
        return fluxo_cadastrar_interativo()
    if args.comando == "sincronizar":
        return cmd_sincronizar()
    if args.comando == "ativar":
        return cmd_ativar(args.slug, no_push=args.no_push)
    if args.comando == "adicionar-ativo":
        return cmd_adicionar_ativo(args.slug, no_push=args.no_push)
    if args.comando == "desativar":
        return cmd_desativar(args.slug, no_push=args.no_push)
    if args.comando == "preview":
        return cmd_preview(args.slug)

    parser.print_help()
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nInterrompido pelo usuário.")
        sys.exit(130)

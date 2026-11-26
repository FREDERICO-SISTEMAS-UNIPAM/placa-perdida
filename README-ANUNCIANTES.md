# 📢 Guia Rápido de Anunciantes — Achou Placa (`achouplaca.com.br`)

Este guia explica como gerenciar, demonstrar e publicar anunciantes no **Achou Placa** direto pelo terminal Linux, com deploy automático na **Cloudflare Pages** via GitHub — sem precisar editar HTML ou JS manualmente.

---

## 🗂️ Como a Arquitetura Funciona

| Arquivo / Pasta | Papel |
|---|---|
| `data/anunciantes.json` | **Catálogo centralizado** com todos os clientes cadastrados e suas configurações. |
| `ads-config.js` | **Sincronizado automaticamente** a partir do JSON (garante carregamento instantâneo e funcionamento offline/`file://`). |
| `assets/logos/` | Pasta recomendada para salvar as logomarcas dos anunciantes (`.png`, `.webp` ou `.svg`). |
| `trocar-anunciante.sh` | **Comando único no terminal** para listar, ativar, colocar em rodízio e publicar na Cloudflare. |
| `painel_anuncios.py` | **Motor Python + menu interativo** no terminal para cadastrar, editar, importar do Google Maps e gerenciar anunciantes. |

> **Regra de ouro:** qualquer campo opcional deixado vazio (`""` ou `null`) — como logo, Instagram, endereço, Google Maps, telefone fixo ou horário — é **ocultado automaticamente** no site sem quebrar o layout no celular nem no computador.

---

## ⚡ Comandos Principais no Terminal

Garanta permissão de execução (só precisa uma vez):

```bash
chmod +x ./trocar-anunciante.sh
```

### 1. Listar todos os anunciantes (com status, validade e link `?preview=`)

```bash
./trocar-anunciante.sh listar
```

Mostra:
- Qual anunciante está **🟢 ATIVO** (ou se o site está em **MODO RODÍZIO**);
- Data de **validade do contrato** com alerta automático quando está perto de vencer ou vencido;
- O **link `?preview=SLUG` pronto para copiar** e mandar no WhatsApp.

---

### 2. Trocar o anunciante ativo (anunciante único + deploy automático)

```bash
./trocar-anunciante.sh ativar <slug>
```

Exemplo:

```bash
./trocar-anunciante.sh ativar patos-moto-pecas
```

O comando automaticamente:
1. Ativa **apenas** `patos-moto-pecas` (`ativo: true`) e desativa todos os demais (`ativo: false`);
2. Atualiza `data/anunciantes.json` e regenera `ads-config.js`;
3. Executa `git add`, `git commit` e `git push` para o GitHub, disparando a publicação na Cloudflare Pages em segundos.

---

### 3. Ativar em Modo Rodízio (2 ou mais anunciantes simultâneos)

```bash
./trocar-anunciante.sh adicionar-ativo <slug>
```

Exemplo (mantém o anunciante atual ativo e adiciona outro no rodízio):

```bash
./trocar-anunciante.sh adicionar-ativo socorro-moto-express
```

Quando há **2 ou mais anunciantes ativos**:
- O banner principal no topo alterna automaticamente entre eles a cada **8 segundos** (configurável em `rodizioSegundos` no `data/anunciantes.json`), com bolinhas e setas de navegação e pausa automática ao passar o mouse/tocar;
- A barra fixa inferior acompanha o anunciante exibido no momento;
- A seção **Serviços Automotivos Recomendados** exibe os cards de todos os anunciantes ativos.

---

### 4. Outros comandos úteis

```bash
# Abrir o menu interativo completo no terminal (cadastrar, editar, remover, publicar)
./trocar-anunciante.sh menu
# ou diretamente:
python3 painel_anuncios.py

# Ir direto para o assistente guiado de cadastro de novo cliente
./trocar-anunciante.sh cadastrar

# Gerar o link ?preview= e uma mensagem pronta de venda para enviar no WhatsApp
./trocar-anunciante.sh preview patos-moto-pecas

# Desativar um anunciante específico e fazer deploy
./trocar-anunciante.sh desativar socorro-moto-express

# Testar ativação localmente SEM fazer git push (ótimo para conferir antes de publicar)
./trocar-anunciante.sh ativar patos-moto-pecas --no-push

# Regerar ads-config.js caso você tenha editado data/anunciantes.json manualmente
./trocar-anunciante.sh sincronizar
```

---

## 🎯 Fluxo de Vendas com Modo Demonstração (`?preview=SLUG`)

Você pode mostrar para um cliente potencial **exatamente como o anúncio dele ficaria ao vivo no site**, sem mexer no anunciante que já está pagando e ativo no ar!

1. Cadastre o cliente como **INATIVO** usando `./trocar-anunciante.sh cadastrar` (opção `[1]` — *Salvar INATIVO*) e confirme a publicação via Git;
   - Como ele fica com `"ativo": false`, **nenhum visitante comum verá o anúncio dele**.
2. Gere o link e a mensagem de venda:
   ```bash
   ./trocar-anunciante.sh preview nome-da-empresa
   ```
3. Envie no WhatsApp do cliente o link:
   ```text
   https://achouplaca.com.br/?preview=nome-da-empresa
   ```
4. Ao abrir o link no celular, o cliente vê o site inteiro personalizado com a marca dele (topo, barra fixa e card), com a tag discreta **`Modo Demonstração`** e sem exibir concorrentes.
5. Fechou o contrato? Ative com **um único comando**:
   ```bash
   ./trocar-anunciante.sh ativar nome-da-empresa
   ```
   *(ou `adicionar-ativo` se ele entrar em rodízio).*

---

## 🖼️ Fluxo de Cadastro de Logos

### Recomendações de imagem
- **Formato ideal:** `.svg`, `.png` (com fundo transparente) ou `.webp`.
- **Tamanho recomendado:** horizontal ~`320×100 px` ou quadrado ~`200×200 px` (leve, de preferência abaixo de `150 KB`).
- **Nome do arquivo:** use o mesmo `slug` do cliente (ex: `assets/logos/patos-moto-pecas.png`).

### Como vincular a logo
1. **Jeito mais fácil (automático pelo terminal):** durante `./trocar-anunciante.sh cadastrar` (ou opção `Editar` do menu), basta informar o caminho do arquivo de imagem no seu computador (ex: `~/Downloads/logo-cliente.png`). O `painel_anuncios.py` **copia automaticamente** para `assets/logos/<slug>.png`, preenche `logoUrl` e inclui no `git add`!
2. **Jeito manual:** salve a imagem dentro de `assets/logos/` e informe `assets/logos/arquivo.png` (ou uma URL `https://...`) no campo `logoUrl`.
3. **Sem logo:** deixe `logoUrl` vazio (`""`). O site oculta a área da imagem automaticamente e destaca o nome da empresa com tipografia e ícone sem desalinhar nada.

---

## 🧾 Estrutura do `data/anunciantes.json`

```json
{
  "siteUrl": "https://achouplaca.com.br",
  "adminWhatsApp": "5534999999999",
  "adminName": "Equipe Comercial Achou Placa",
  "rodizioSegundos": 8,
  "anunciantes": [
    {
      "slug": "patos-moto-pecas",
      "ativo": false,
      "nome": "Patos Moto Peças & Oficina",
      "categoria": "Moto Peças & Mecânica",
      "slogan": "Troca de óleo express, pneus e revisão sem fila.",
      "logoUrl": "assets/logos/patos-moto-pecas.svg",
      "endereco": "Av. Fátima Porto, 1420 - Centro, Patos de Minas/MG",
      "googleMapsUrl": "https://www.google.com/maps/search/?api=1&query=...",
      "horarioFuncionamento": "Seg a Sex 08h às 18h • Sáb 08h às 13h",
      "whatsapp": "5534998112233",
      "mensagemWhatsapp": "Olá! Vi seu anúncio no Achou Placa.",
      "instagram": "@patosmotopecas",
      "ctaTexto": "Orçamento no WhatsApp",
      "validadeContrato": "2027-02-28",
      "tema": "moto",
      "icone": "🏍️",
      "tag": "Desconto p/ Motoboys",
      "telefoneFixo": "",
      "telefoneFixoTexto": "",
      "avaliacao": "4,9 ★★★★★ (240 avaliações no Google)",
      "servicos": [
        "Troca de óleo express sem fila",
        "Pneus, câmaras e kit relação original"
      ]
    }
  ]
}
```

### Campos principais

| Campo | Obrigatório? | Observação |
|---|---|---|
| `slug` | Sim | Identificador único em minúsculas com hífen (`?preview=SLUG` e comandos CLI). |
| `ativo` | Sim | `true` exibe no site; `false` mantém oculto (mas acessível via `?preview=SLUG`). |
| `nome` | Sim | Nome comercial exibido no topo, barra fixa e card. |
| `categoria` | Recomendado | Ex: `Moto Peças & Mecânica`, `Chaveiro 24h`, `Borracharia`. |
| `slogan` | Opcional | Frase curta de destaque / descrição dos serviços. |
| `logoUrl` | Opcional | Caminho relativo (`assets/logos/...`) ou URL `https://...`. Vazio oculta sem quebrar. |
| `endereco` | Opcional | Endereço físico da empresa. |
| `googleMapsUrl` | Opcional | Link direto do Google Maps / rota GPS. |
| `horarioFuncionamento` | Opcional | Ex: `Seg a Sex 08h às 18h` ou `Atendimento 24 horas`. |
| `whatsapp` | Opcional | Apenas números com DDI `55` + DDD (ex: `5534998112233`). |
| `mensagemWhatsapp` | Opcional | Mensagem pré-preenchida ao clicar no botão do WhatsApp. |
| `instagram` | Opcional | `@usuario` ou URL completa. |
| `ctaTexto` | Opcional | Texto do botão principal (padrão: `Chamar no WhatsApp`). |
| `validadeContrato` | Opcional | Data no formato `AAAA-MM-DD` (monitorada no comando `listar`). |
| `tema` | Opcional | `padrao` (escuro/ciano), `moto` (asfalto/âmbar) ou `enigma` (amarelo/azul/vermelho). |
| `icone`, `tag`, `avaliacao`, `telefoneFixo`, `telefoneFixoTexto`, `servicos` | Opcionais | Extras que enriquecem o anúncio quando preenchidos e somem quando vazios. |

---

## 🧪 Teste Local Rápido no Navegador

Para visualizar localmente antes de fazer deploy:

```bash
python3 -m http.server 8080
```

Depois abra no navegador:
- **Site normal (anunciante ativo):** `http://localhost:8080/`
- **Modo demonstração (exemplos moto):**
  - `http://localhost:8080/?preview=patos-moto-pecas`
  - `http://localhost:8080/?preview=socorro-moto-express`
  - `http://localhost:8080/?preview=duas-rodas-capacetes`
  - `http://localhost:8080/?preview=chaveiro-enigma`

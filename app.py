# ============================================================
# M3 SELECT — CAPTAÇÃO INTELIGENTE · BACKEND (Flask)
# ------------------------------------------------------------
# Arquitetura para o Render (plano gratuito):
#   - UM único Web Service: o Flask serve o index.html na raiz
#     e expõe a API em /api/buscar. Assim não há problema de
#     CORS na prática (mesma origem) e você usa só 1 instância.
#   - Flask-CORS fica ativo mesmo assim, para o caso de você
#     hospedar o frontend em outro lugar no futuro.
#
# AVISOS IMPORTANTES (leia antes de confiar no scraper):
#   1. OLX e Viva Real usam anti-bot profissional que bloqueia
#      IPs de datacenter (como os do Render). Espere que o
#      fallback dispare com frequência. Headers realistas
#      resolvem apenas bloqueios básicos.
#   2. Scraping viola os Termos de Uso desses portais. Use por
#      sua conta e risco; a rota profissional é integração via
#      feed/CRM parceiro.
#   3. Os seletores/estruturas de página mudam sem aviso. Se o
#      scraper parar de extrair, ajuste as funções scrape_*.
#   4. O fallback NUNCA inventa página de anúncio: os cards
#      simulados são rotulados e o link aponta para a BUSCA
#      REAL do portal com os filtros aplicados.
# ============================================================

import json
import random
import unicodedata
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS

app = Flask(__name__)
CORS(app)  # permite requisições de outras origens (frontend separado)

# ------------------------------------------------------------
# Configuração de rede: headers de navegador real + timeout
# ------------------------------------------------------------
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.6",
    "Referer": "https://www.google.com/",
    "Upgrade-Insecure-Requests": "1",
}
TIMEOUT = 12          # segundos por requisição a portal
MAX_POR_PORTAL = 5    # imóveis extraídos por portal

# UF → slug do nome do estado (Viva Real usa o nome completo na URL)
ESTADOS = {
    "AC": "acre", "AL": "alagoas", "AP": "amapa", "AM": "amazonas",
    "BA": "bahia", "CE": "ceara", "DF": "distrito-federal",
    "ES": "espirito-santo", "GO": "goias", "MA": "maranhao",
    "MT": "mato-grosso", "MS": "mato-grosso-do-sul", "MG": "minas-gerais",
    "PA": "para", "PB": "paraiba", "PR": "parana", "PE": "pernambuco",
    "PI": "piaui", "RJ": "rio-de-janeiro", "RN": "rio-grande-do-norte",
    "RS": "rio-grande-do-sul", "RO": "rondonia", "RR": "roraima",
    "SC": "santa-catarina", "SP": "sao-paulo", "SE": "sergipe",
    "TO": "tocantins",
}


# ------------------------------------------------------------
# Utilidades
# ------------------------------------------------------------
def slug(txt: str) -> str:
    """'Vila Nova' -> 'vila-nova' (minúsculas, sem acento, hífens)."""
    txt = unicodedata.normalize("NFD", txt)
    txt = "".join(c for c in txt if unicodedata.category(c) != "Mn")
    txt = "".join(c if c.isalnum() or c.isspace() or c == "-" else "" for c in txt.lower())
    return "-".join(txt.split())


def termos_livres(p: dict) -> str:
    """Termos de texto livre para buscas por palavra-chave."""
    partes = [p["tipo"].lower()]
    if p.get("quartos"):
        partes.append(f"{p['quartos']} quartos")
    partes += [p["bairro"], p["cidade"]]
    return " ".join(partes)


# ------------------------------------------------------------
# URLs de busca reais (usadas pelo scraper E pelo fallback)
# ------------------------------------------------------------
def url_busca_olx(p: dict) -> str:
    return (
        f"https://www.olx.com.br/imoveis/venda/estado-{p['uf'].lower()}"
        f"?q={quote_plus(termos_livres(p))}&ps={p['preco_min']}&pe={p['preco_max']}"
    )


def url_busca_vivareal(p: dict) -> str:
    tipos = {
        "Apartamento": "apartamento_residencial",
        "Casa": "casa_residencial",
        "Sala Comercial": "sala_comercial",
        "Terreno": "lote-terreno_residencial",
    }
    url = (
        f"https://www.vivareal.com.br/venda/{ESTADOS[p['uf']]}/{slug(p['cidade'])}"
        f"/bairros/{slug(p['bairro'])}/{tipos[p['tipo']]}"
        f"/?precoDesde={p['preco_min']}&precoAte={p['preco_max']}"
    )
    if p.get("quartos"):
        url += f"&quartos={p['quartos']}"
    return url


# ------------------------------------------------------------
# SCRAPERS
# Estratégia em camadas, da mais robusta para a mais frágil:
#   1) JSON-LD (schema.org) — muitos portais publicam a lista
#      de anúncios em <script type="application/ld+json">.
#   2) __NEXT_DATA__ — apps Next.js embutem o estado da página.
#   3) Seletores HTML — última tentativa; quebram com facilidade.
# Cada função devolve lista de dicts normalizados ou levanta erro.
# ------------------------------------------------------------
def _extrair_json_ld(soup: BeautifulSoup) -> list:
    """Camada 1: procura ItemList de anúncios no JSON-LD da página."""
    itens = []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        blocos = data if isinstance(data, list) else [data]
        for bloco in blocos:
            lista = bloco.get("itemListElement") if isinstance(bloco, dict) else None
            if not lista:
                continue
            for el in lista:
                item = el.get("item", el) if isinstance(el, dict) else {}
                url = item.get("url") or el.get("url")
                nome = item.get("name") or el.get("name")
                if url and nome:
                    oferta = item.get("offers") or {}
                    preco = oferta.get("price") if isinstance(oferta, dict) else None
                    foto = item.get("image")
                    if isinstance(foto, list):
                        foto = foto[0] if foto else None
                    itens.append({
                        "titulo": nome,
                        "url": url,
                        "preco": float(preco) if preco else None,
                        "foto": foto,
                    })
    return itens


def scrape_olx(p: dict) -> list:
    """OLX: tenta __NEXT_DATA__ (props.pageProps.ads) e JSON-LD."""
    resp = requests.get(url_busca_olx(p), headers=HEADERS, timeout=TIMEOUT)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    resultados = []

    # Camada 2: estado Next.js com a lista de anúncios
    script = soup.find("script", id="__NEXT_DATA__")
    if script and script.string:
        try:
            data = json.loads(script.string)
            ads = data.get("props", {}).get("pageProps", {}).get("ads", []) or []
            for ad in ads:
                if not ad.get("url"):
                    continue
                resultados.append({
                    "titulo": ad.get("subject") or "Imóvel na OLX",
                    "url": ad["url"],
                    "preco": _preco_para_numero(ad.get("price")),
                    "foto": ad.get("thumbnail"),
                })
        except (json.JSONDecodeError, AttributeError):
            pass

    # Camada 1 como reforço
    if not resultados:
        resultados = _extrair_json_ld(soup)

    if not resultados:
        raise ValueError("OLX: nenhuma estratégia de extração encontrou anúncios")
    return _normalizar(resultados, "OLX", p)


def scrape_vivareal(p: dict) -> list:
    """Viva Real: tenta JSON-LD e depois seletores de card no HTML."""
    resp = requests.get(url_busca_vivareal(p), headers=HEADERS, timeout=TIMEOUT)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    resultados = _extrair_json_ld(soup)

    # Camada 3: seletores HTML (os mais sujeitos a quebrar)
    if not resultados:
        for card in soup.select('article[class*="property-card"], div[data-type="property"]'):
            link = card.select_one("a[href]")
            if not link:
                continue
            href = link["href"]
            if href.startswith("/"):
                href = "https://www.vivareal.com.br" + href
            titulo_el = card.select_one('[class*="title"], h2, h3')
            preco_el = card.select_one('[class*="price"]')
            img_el = card.select_one("img[src]")
            resultados.append({
                "titulo": titulo_el.get_text(strip=True) if titulo_el else "Imóvel no Viva Real",
                "url": href,
                "preco": _preco_para_numero(preco_el.get_text(strip=True)) if preco_el else None,
                "foto": img_el["src"] if img_el else None,
            })

    if not resultados:
        raise ValueError("Viva Real: nenhuma estratégia de extração encontrou anúncios")
    return _normalizar(resultados, "Viva Real", p)


def _preco_para_numero(valor) -> float | None:
    """'R$ 550.000' -> 550000.0; devolve None se não der para converter."""
    if valor is None:
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    digitos = "".join(c for c in str(valor) if c.isdigit())
    return float(digitos) if digitos else None


def _normalizar(itens: list, portal: str, p: dict) -> list:
    """Aplica limite, filtra pela faixa de preço quando o preço veio
    na extração, e carimba o portal de origem."""
    saida = []
    for item in itens:
        preco = item.get("preco")
        # Se o portal ignorou o filtro de preço na URL, filtramos aqui
        if preco and not (p["preco_min"] <= preco <= p["preco_max"]):
            continue
        saida.append({
            "portal": portal,
            "titulo": item["titulo"],
            "url": item["url"],
            "preco": preco,
            "foto": item.get("foto"),
            "simulado": False,
        })
        if len(saida) >= MAX_POR_PORTAL:
            break
    if not saida:
        raise ValueError(f"{portal}: anúncios extraídos, mas nenhum dentro da faixa")
    return saida


# ------------------------------------------------------------
# FALLBACK — dados ilustrativos SEMPRE rotulados
# Regras de honestidade (não remova):
#   - todo card leva "simulado": True → o frontend exibe a badge
#     "DADOS ILUSTRATIVOS" e o aviso geral;
#   - o link do card é a BUSCA REAL do portal com os filtros do
#     perfil — nunca uma página de anúncio inventada.
# ------------------------------------------------------------
TITULOS_FALLBACK = {
    "Apartamento": [
        "Apartamento {q} quartos com sacada em {bairro}",
        "Apto {q} dormitórios, andar alto, {bairro}",
        "Apartamento {q} quartos próximo a comércio, {bairro}",
    ],
    "Casa": [
        "Casa {q} quartos com quintal em {bairro}",
        "Sobrado {q} dormitórios em rua tranquila, {bairro}",
        "Casa térrea {q} quartos, {bairro}",
    ],
    "Sala Comercial": [
        "Sala comercial pronta para uso em {bairro}",
        "Conjunto comercial com portaria, {bairro}",
        "Sala ampla em ponto de fluxo, {bairro}",
    ],
    "Terreno": [
        "Terreno plano pronto para construir em {bairro}",
        "Lote residencial com documentação em dia, {bairro}",
        "Terreno em rua pavimentada, {bairro}",
    ],
}


def gerar_fallback(p: dict, motivo: str) -> list:
    """4 cards ilustrativos, dentro da faixa de preço do perfil."""
    portais = [
        ("OLX", url_busca_olx(p)),
        ("Viva Real", url_busca_vivareal(p)),
    ]
    cards = []
    for i in range(4):
        portal, url_busca = portais[i % 2]
        titulo = random.choice(TITULOS_FALLBACK[p["tipo"]]).format(
            q=p.get("quartos") or "", bairro=p["bairro"]
        ).replace("  ", " ")
        preco = round(random.uniform(p["preco_min"], p["preco_max"]) / 1000) * 1000
        cards.append({
            "portal": portal,
            "titulo": titulo,
            "url": url_busca,  # link REAL para a busca do portal
            "preco": preco,
            "foto": None,      # o frontend usa imagem placeholder local
            "simulado": True,
            "motivo": motivo,
        })
    return cards


# ------------------------------------------------------------
# ROTAS
# ------------------------------------------------------------
@app.route("/")
def home():
    """Serve o frontend a partir do mesmo serviço (sem CORS)."""
    return send_from_directory(".", "index.html")


@app.route("/api/buscar", methods=["POST"])
def buscar():
    dados = request.get_json(silent=True) or {}

    # --- validação do payload ---
    obrigatorios = ["tipo", "cidade", "uf", "valor", "margem", "bairro"]
    faltando = [c for c in obrigatorios if not dados.get(c)]
    if faltando:
        return jsonify({"erro": f"Campos obrigatórios ausentes: {', '.join(faltando)}"}), 400
    if dados["uf"] not in ESTADOS:
        return jsonify({"erro": "UF inválida"}), 400
    if dados["tipo"] not in TITULOS_FALLBACK:
        return jsonify({"erro": "Tipo de imóvel inválido"}), 400

    try:
        valor = float(dados["valor"])
        margem = float(dados["margem"])
        assert valor >= 10000 and 0 < margem <= 50
    except (ValueError, AssertionError):
        return jsonify({"erro": "Valor base ou margem inválidos"}), 400

    # --- lógica de margem: valor ± tolerância ---
    perfil = {
        "tipo": dados["tipo"],
        "cidade": str(dados["cidade"]).strip(),
        "uf": dados["uf"],
        "bairro": str(dados["bairro"]).strip(),
        "quartos": int(dados["quartos"]) if dados.get("quartos") else None,
        "preco_min": int(valor * (1 - margem / 100)),
        "preco_max": int(valor * (1 + margem / 100)),
    }

    # --- varredura com try/except por portal ---
    resultados, falhas = [], []
    for nome, funcao in [("OLX", scrape_olx), ("Viva Real", scrape_vivareal)]:
        try:
            resultados += funcao(perfil)
        except Exception as exc:  # anti-bot, timeout, mudança de layout…
            falhas.append(f"{nome}: {type(exc).__name__}")

    # --- fallback de segurança: nunca quebrar na tela do corretor ---
    if resultados:
        modo = "parcial" if falhas else "real"
        aviso = (
            f"Alguns portais não responderam ({'; '.join(falhas)}). "
            "Exibindo apenas os resultados obtidos."
        ) if falhas else None
    else:
        modo = "simulado"
        motivo = "; ".join(falhas) or "portais indisponíveis"
        resultados = gerar_fallback(perfil, motivo)
        aviso = (
            "Os portais bloquearam a varredura automática neste momento. "
            "Os cards abaixo são ILUSTRATIVOS (dados de exemplo dentro do perfil) "
            "e cada botão abre a busca real do portal com os filtros aplicados."
        )

    return jsonify({
        "modo": modo,                     # real | parcial | simulado
        "aviso": aviso,
        "faixa": {"min": perfil["preco_min"], "max": perfil["preco_max"]},
        "links_busca": {                  # sempre disponíveis, para conferência manual
            "OLX": url_busca_olx(perfil),
            "Viva Real": url_busca_vivareal(perfil),
        },
        "resultados": resultados,
    })


@app.route("/api/saude")
def saude():
    """Endpoint simples para monitoramento/uptime pings."""
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    # Execução local apenas. No Render, use: gunicorn app:app
    app.run(host="0.0.0.0", port=5000, debug=True)

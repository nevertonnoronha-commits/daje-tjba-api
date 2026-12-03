#!/usr/bin/env python3
"""
Consulta situação de DAJE no portal eSelo do TJBA.
Usa OCR (ddddocr) para resolver o CAPTCHA automaticamente.

Uso:
    python3 consulta_daje.py <emissor> <serie> <numero>
    python3 consulta_daje.py 1583 002 155347

Quando o TJBA disponibilizar a API sem CAPTCHA, substitua a função
`consultar_daje` pela chamada direta à API.
"""

import sys
import re
import time
import warnings
import requests
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

try:
    import ddddocr
    OCR_DISPONIVEL = True
except ImportError:
    OCR_DISPONIVEL = False
    print("AVISO: ddddocr não instalado. Use: pip install ddddocr", file=sys.stderr)

BASE_URL = "https://eselo.tjba.jus.br"
MAX_TENTATIVAS_CAPTCHA = 5


def _get_ocr():
    if not OCR_DISPONIVEL:
        raise RuntimeError("ddddocr não está instalado")
    return ddddocr.DdddOcr(show_ad=False)


def _nova_sessao() -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "pt-BR,pt;q=0.9",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    })
    return s


def _extrair_view_state(soup: BeautifulSoup) -> str:
    el = soup.find("input", {"name": "javax.faces.ViewState"})
    if not el:
        raise ValueError("javax.faces.ViewState não encontrado na página")
    return el["value"]


def _extrair_view_state_form(soup: BeautifulSoup, form_id: str) -> str:
    form = soup.find("form", {"id": form_id})
    if form:
        el = form.find("input", {"name": "javax.faces.ViewState"})
        if el:
            return el["value"]
    return _extrair_view_state(soup)


def _iniciar_sessao_e_navegar(session: requests.Session) -> str:
    """Abre o site, navega para a aba Consultar DAJE e retorna o ViewState."""
    r = session.get(f"{BASE_URL}/", timeout=15)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    view_state = _extrair_view_state(soup)

    r = session.post(
        f"{BASE_URL}/index.faces",
        data={
            "frmLinksHome": "frmLinksHome",
            "commandButtonConsultarDAJE": "",
            "javax.faces.ViewState": view_state,
        },
        timeout=15,
    )
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    return _extrair_view_state_form(soup, "j_idt200")


def _resolver_captcha(session: requests.Session, ocr) -> str:
    r = session.get(f"{BASE_URL}/simpleCaptcha.png", timeout=10)
    r.raise_for_status()
    return ocr.classification(r.content).strip()


def _parse_tabela_detalhes(tabela) -> dict:
    """
    Extrai pares label→valor da tabela de detalhes.
    A tabela tem linhas com múltiplos pares em colunas alternadas (label, valor, label, valor...).
    """
    mapa_campos = {
        "Data de emissão": "data_emissao",
        "Hora de emissão": "hora_emissao",
        "Data de vencimento": "data_vencimento",
        "Novo Código do Cartório": "codigo_cartorio",
        "Denominação do Cartório": "cartorio",
        "Comarca": "comarca",
        "Tipo de Daje": "tipo_daje",
        "Descrição tipo do ato": "descricao_ato",
        "Contribuinte": "contribuinte",
        "CPF / CNPJ": "cpf_cnpj",
        "Situação": "situacao",
        "Daje Bloqueado": "bloqueado",
        "Observação": "observacao",
        "Valor da DAJE": "valor",
        "DAJE": "numero_daje",
    }

    dados = {}
    for tr in tabela.find_all("tr"):
        tds = tr.find_all("td")
        if not tds:
            continue

        # Iterar de 2 em 2 (label, valor) mas há linhas com colspan onde [0]=label, [1]=valor
        i = 0
        while i < len(tds):
            label = tds[i].get_text(strip=True)
            if label in mapa_campos and i + 1 < len(tds):
                valor = tds[i + 1].get_text(strip=True)
                dados[mapa_campos[label]] = valor
                i += 2
            else:
                i += 1

    return dados


def _parse_resultado(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")

    # Verificar mensagens de erro
    erros = soup.find_all("li", class_="msg_red")
    if erros:
        msgs = [e.get_text(strip=True) for e in erros]
        return {"sucesso": False, "mensagem": " | ".join(msgs)}

    if "Resultado DAJE" not in html and "Detalhes do DAJE" not in html:
        return {"sucesso": False, "mensagem": "Página de resultado não encontrada"}

    resultado = {"sucesso": True}

    # Tabela de detalhes do DAJE (summary pode ter encoding duplo nos acentos)
    tabela = soup.find(
        "table",
        summary=re.compile(r"Resultado da consulta do DAJE"),
    )
    if tabela:
        resultado.update(_parse_tabela_detalhes(tabela))

    # Fallback: número via span específico
    if "numero_daje" not in resultado:
        span = soup.find("span", id=re.compile(r"numero_daj_princ$"))
        if span:
            resultado["numero_daje"] = span.get_text(strip=True)

    # Fallback: valor via span específico
    if "valor" not in resultado:
        span = soup.find("span", id=re.compile(r"valor_daje_princ$"))
        if span:
            resultado["valor"] = span.get_text(strip=True)

    # Pago?
    situacao = resultado.get("situacao", "").upper()
    resultado["pago"] = "PAGO" in situacao
    resultado["bloqueado"] = resultado.get("bloqueado", "").upper() == "SIM"

    # Tabela de pagamentos
    tabela_pag = soup.find(
        "table",
        summary=re.compile(r"Resultado da consulta do DAJE.*Pagamentos"),
    )
    if tabela_pag:
        pagamentos = []
        linhas = tabela_pag.find_all("tr")[1:]  # pula cabeçalho
        for tr in linhas:
            tds = tr.find_all("td")
            if len(tds) >= 4:
                pagamentos.append({
                    "banco": tds[0].get_text(strip=True),
                    "agencia": tds[1].get_text(strip=True),
                    "data_pagamento": tds[2].get_text(strip=True),
                    "valor_pago": tds[3].get_text(strip=True),
                })
        resultado["pagamentos"] = pagamentos

    return resultado


def consultar_daje(emissor: str, serie: str, numero: str) -> dict:
    """
    Consulta a situação de um DAJE no portal eSelo do TJBA.

    Args:
        emissor: código do cartório emissor (ex: "1583")
        serie:   série do DAJE (ex: "002")
        numero:  número do DAJE (ex: "155347")

    Returns:
        dict com chaves:
            sucesso (bool), pago (bool), situacao (str),
            numero_daje, valor, data_emissao, data_vencimento,
            cartorio, comarca, contribuinte, cpf_cnpj,
            pagamentos (list), mensagem (str, em caso de erro)
    """
    serie_padded = serie.zfill(3)
    ocr = _get_ocr()

    for tentativa in range(1, MAX_TENTATIVAS_CAPTCHA + 1):
        try:
            session = _nova_sessao()
            view_state = _iniciar_sessao_e_navegar(session)
            captcha = _resolver_captcha(session, ocr)

            r = session.post(
                f"{BASE_URL}/index.faces",
                data={
                    "j_idt200": "j_idt200",
                    "emissor": emissor,
                    "serie": serie_padded,
                    "nDaje": numero,
                    "answer": captcha,
                    "commandButtonConsultarDajRestituir": "Consultar",
                    "javax.faces.ViewState": view_state,
                },
                timeout=15,
            )
            r.raise_for_status()

            resultado = _parse_resultado(r.text)

            if not resultado["sucesso"]:
                msg = resultado.get("mensagem", "")
                # Erros definitivos sobre os dados informados → não adianta tentar de novo
                dados_errados = any(
                    x in msg.upper()
                    for x in ["NÃO ENCONTRADO", "SÉRIE DEVE", "EMISSOR", "NÚMERO"]
                )
                if dados_errados:
                    return resultado
                # Pode ser CAPTCHA errado → tenta novamente
                if tentativa < MAX_TENTATIVAS_CAPTCHA:
                    time.sleep(1)
                    continue
                return resultado

            return resultado

        except (requests.RequestException, ValueError) as exc:
            if tentativa >= MAX_TENTATIVAS_CAPTCHA:
                return {"sucesso": False, "mensagem": f"Erro de conexão: {exc}"}
            time.sleep(2)

    return {"sucesso": False, "mensagem": "CAPTCHA não resolvido após várias tentativas"}


def formatar_resultado(r: dict) -> str:
    if not r.get("sucesso"):
        return f"❌ Erro: {r.get('mensagem', 'desconhecido')}"

    linhas = [
        f"DAJE:            {r.get('numero_daje', '-')}",
        f"Situação:        {r.get('situacao', '-')}",
        f"Pago:            {'✅ SIM' if r.get('pago') else '❌ NÃO'}",
        f"Bloqueado:       {'⚠️  SIM' if r.get('bloqueado') else 'NÃO'}",
        f"Valor:           {r.get('valor', '-')}",
        f"Data emissão:    {r.get('data_emissao', '-')} {r.get('hora_emissao', '')}".strip(),
        f"Vencimento:      {r.get('data_vencimento', '-')}",
        f"Cartório:        {r.get('cartorio', '-')}",
        f"Comarca:         {r.get('comarca', '-')}",
        f"Contribuinte:    {r.get('contribuinte', '-')}",
        f"CPF/CNPJ:        {r.get('cpf_cnpj', '-')}",
        f"Observação:      {r.get('observacao', '-')}",
    ]

    pagamentos = r.get("pagamentos", [])
    if pagamentos:
        linhas.append(f"\nPagamentos ({len(pagamentos)}):")
        for p in pagamentos:
            linhas.append(f"  {p['banco']:10}  {p['data_pagamento']}  {p['valor_pago']}")

    return "\n".join(linhas)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        print(f"Uso: python3 {sys.argv[0]} <emissor> <serie> <numero>")
        print(f"Ex:  python3 {sys.argv[0]} 1583 002 155347")
        sys.exit(1)

    emissor_arg, serie_arg, numero_arg = sys.argv[1], sys.argv[2], sys.argv[3]
    print(f"Consultando DAJE {emissor_arg}.{serie_arg.zfill(3)}.{numero_arg} ...")

    res = consultar_daje(emissor_arg, serie_arg, numero_arg)
    print(formatar_resultado(res))

    # Exit code: 0=pago, 1=não pago, 2=erro
    if not res.get("sucesso"):
        sys.exit(2)
    sys.exit(0 if res.get("pago") else 1)

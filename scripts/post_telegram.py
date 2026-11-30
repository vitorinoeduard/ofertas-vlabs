#!/usr/bin/env python3
"""Posta novas ofertas do Mercado Livre no Telegram quando ofertas.json é atualizado."""

import html
import http.client
import json
import math
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

OFERTAS_FILE = "ofertas.json"
MERCADO_LIVRE_DOMAINS = (
    "mercadolivre.com",
    "mercadolivre.com.br",
    "meli.la",
)
AMAZON_DOMAINS = (
    "amazon.com",
    "amazon.com.br",
    "amzn.to",
    "amzn.com",
)


def load_current_offers(file_path: Path) -> list[dict]:
    """Lê o arquivo ofertas.json atual do repositório."""
    with file_path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError(f"{file_path.name} deve conter uma lista JSON de ofertas.")
    return data


def load_previous_offers(repo_root: Path, relative_path: str = OFERTAS_FILE) -> list[dict]:
    """Lê a versão anterior de ofertas.json a partir de HEAD~1 via git."""
    try:
        result = subprocess.run(
            ["git", "show", f"HEAD~1:{relative_path}"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Aviso: não foi possível executar git show HEAD~1:{relative_path} ({exc}).")
        return []

    if result.returncode != 0:
        print(
            f"Aviso: versão anterior ({relative_path} em HEAD~1) indisponível; "
            "tratando como primeiro commit ou arquivo recém-criado."
        )
        return []

    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        print(f"Aviso: falha ao interpretar JSON anterior de HEAD~1 ({exc}).")
        return []

    return data if isinstance(data, list) else []


def _matches_domain(hostname: str, domains: tuple[str, ...]) -> bool:
    """Retorna True se o hostname corresponder exatamente ou for subdomínio permitido."""
    host = hostname.lower().rstrip(".")
    return any(host == domain or host.endswith(f".{domain}") for domain in domains)


def _is_amazon_host(hostname: str) -> bool:
    """Identifica domínios da Amazon para ignorá-los completamente."""
    host = hostname.lower().rstrip(".")
    if _matches_domain(host, AMAZON_DOMAINS):
        return True
    return host.startswith("amazon.") or ".amazon." in host


def is_mercado_livre(offer: dict) -> bool:
    """Retorna True apenas para ofertas válidas do Mercado Livre, ignorando links da Amazon."""
    raw_url = str(offer.get("url") or "").strip()
    loja = str(offer.get("loja") or "").strip().lower()

    if not raw_url or loja == "amazon":
        return False

    parsed = urllib.parse.urlparse(raw_url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        return False

    hostname = parsed.hostname.lower().rstrip(".")
    if _is_amazon_host(hostname):
        return False

    return _matches_domain(hostname, MERCADO_LIVRE_DOMAINS) or loja == "mercado livre"


def find_new_mercado_livre_offers(
    current_offers: list[dict], previous_offers: list[dict]
) -> list[dict]:
    """Retorna apenas ofertas recém-adicionadas do Mercado Livre comparando pelo campo id."""
    previous_ids = {
        str(item["id"])
        for item in previous_offers
        if isinstance(item, dict) and item.get("id")
    }

    seen_ids: set[str] = set()
    new_ml_offers: list[dict] = []

    for offer in current_offers:
        if not isinstance(offer, dict):
            continue
        offer_id = offer.get("id")
        if not offer_id:
            continue
        offer_id_str = str(offer_id)
        if offer_id_str in previous_ids or offer_id_str in seen_ids:
            continue
        seen_ids.add(offer_id_str)

        if is_mercado_livre(offer):
            new_ml_offers.append(offer)

    return new_ml_offers


def summarize_description(offer: dict, max_length: int = 140) -> str:
    """Retorna descricao_curta se existir, ou resume descricao na 1ª frase / até max_length chars."""
    short_desc = str(offer.get("descricao_curta") or "").strip()
    if short_desc:
        return short_desc

    raw_desc = " ".join(str(offer.get("descricao") or "").split())
    if not raw_desc:
        return ""

    first_sentence = re.split(r"(?<=[.!?])(?:\s+|$)", raw_desc, maxsplit=1)[0].strip()
    if len(first_sentence) <= max_length:
        return first_sentence

    window = first_sentence[: max_length + 1]
    if " " in window:
        truncated = window.rsplit(" ", 1)[0]
    else:
        truncated = first_sentence[:max_length]
    truncated = truncated.rstrip(" ,;:-")
    return f"{truncated}..."


def parse_price(value: object) -> float | None:
    """Converte número ou string monetária (ex: '199,90', '1.234,56') para float."""
    if value is None or isinstance(value, bool):
        return None

    if isinstance(value, (int, float)):
        parsed = float(value)
        return parsed if math.isfinite(parsed) and parsed > 0 else None

    if not isinstance(value, str):
        return None

    cleaned = value.strip()
    if not cleaned:
        return None

    cleaned = re.sub(r"^\s*R\$\s*", "", cleaned, flags=re.IGNORECASE).strip()
    cleaned = cleaned.replace(" ", "")

    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    elif cleaned.count(".") > 1:
        cleaned = cleaned.replace(".", "")

    try:
        parsed = float(cleaned)
    except ValueError:
        return None

    return parsed if math.isfinite(parsed) and parsed > 0 else None


def format_price_brl(value: float) -> str:
    """Formata um valor numérico no padrão monetário brasileiro (R$ 1.234,56)."""
    formatted = f"{value:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"R$ {formatted}"


def build_price_block(offer: dict) -> str:
    """Monta o bloco HTML de preço e desconto, ou string vazia se não houver preço."""
    preco_atual = parse_price(offer.get("preco_atual"))
    if preco_atual is None:
        return ""

    preco_original = parse_price(offer.get("preco_original"))
    preco_atual_fmt = format_price_brl(preco_atual)
    aviso = "<i>⚠️ Valor conferido na postagem, sujeito a alteração</i>"

    if preco_original is not None and preco_original > preco_atual:
        desconto = round((1 - preco_atual / preco_original) * 100)
        preco_original_fmt = format_price_brl(preco_original)
        return (
            f"❌ De: <s>{preco_original_fmt}</s>\n"
            f"💰 <b>Por: {preco_atual_fmt} ({desconto}% OFF)</b>\n"
            f"{aviso}"
        )

    return f"💰 <b>Por: {preco_atual_fmt}</b>\n{aviso}"


def format_message(offer: dict) -> str:
    """Formata a mensagem HTML da oferta para envio ao Telegram."""
    titulo = html.escape(str(offer.get("titulo") or "").strip())
    descricao_resumida = html.escape(summarize_description(offer))
    bloco_preco = build_price_block(offer)
    url = html.escape(str(offer.get("url") or "").strip())

    sections = [f"🔥 <b>{titulo}</b>"]
    if descricao_resumida:
        sections.append(descricao_resumida)
    if bloco_preco:
        sections.append(bloco_preco)
    sections.append(f"👇 <b>Confira a oferta no Mercado Livre:</b>\n{url}")

    return "\n\n".join(sections)


def redact_token(text: str, bot_token: str) -> str:
    """Remove ocorrências do token (bruto ou URL-encoded) de mensagens de erro/log."""
    if not bot_token:
        return text
    redacted = text.replace(bot_token, "[REDACTED]")
    encoded_token = urllib.parse.quote(bot_token, safe="")
    if encoded_token != bot_token:
        redacted = redacted.replace(encoded_token, "[REDACTED]")
    return redacted


def send_telegram_message(bot_token: str, chat_id: str, message: str) -> None:
    """Envia uma mensagem HTML utilizando a API sendMessage do Telegram."""
    api_url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = urllib.parse.urlencode(
        {
            "chat_id": chat_id,
            "text": message,
            "parse_mode": "HTML",
        }
    ).encode("utf-8")

    request = urllib.request.Request(api_url, data=payload, method="POST")

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        error_body = redact_token(
            exc.read().decode("utf-8", errors="replace"), bot_token
        )
        raise RuntimeError(
            f"Erro HTTP {exc.code} ao chamar API do Telegram: {error_body}"
        ) from None
    except urllib.error.URLError as exc:
        reason = redact_token(str(exc.reason), bot_token)
        raise RuntimeError(
            f"Erro de conexão ao chamar API do Telegram: {reason}"
        ) from None
    except (TimeoutError, http.client.HTTPException, OSError) as exc:
        details = redact_token(str(exc), bot_token)
        raise RuntimeError(
            f"Falha de rede ao chamar API do Telegram: {details}"
        ) from None

    try:
        result = json.loads(body)
    except json.JSONDecodeError:
        safe_body = redact_token(body, bot_token)
        raise RuntimeError(
            f"Resposta não-JSON da API do Telegram: {safe_body}"
        ) from None

    if not result.get("ok"):
        safe_body = redact_token(body, bot_token)
        raise RuntimeError(f"Resposta inválida da API do Telegram: {safe_body}")


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    ofertas_path = repo_root / OFERTAS_FILE

    current_offers = load_current_offers(ofertas_path)
    previous_offers = load_previous_offers(repo_root, OFERTAS_FILE)
    new_offers = find_new_mercado_livre_offers(current_offers, previous_offers)

    if not new_offers:
        print("Não há ofertas novas do Mercado Livre.")
        return 0

    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

    if not bot_token or not chat_id:
        print(
            "Erro: variáveis de ambiente TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID "
            "devem estar definidas.",
            file=sys.stderr,
        )
        return 1

    sent_ids: list[str] = []
    for offer in new_offers:
        offer_id = str(offer["id"])
        message = format_message(offer)
        try:
            send_telegram_message(bot_token, chat_id, message)
        except RuntimeError as exc:
            print(redact_token(str(exc), bot_token), file=sys.stderr)
            return 1
        sent_ids.append(offer_id)
        print(f"Oferta enviada para o Telegram: {offer_id}")

    print(f"IDs enviados: {', '.join(sent_ids)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

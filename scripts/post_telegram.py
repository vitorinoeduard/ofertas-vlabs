#!/usr/bin/env python3
"""Posta novas ofertas do Mercado Livre, Amazon e Shopee no Telegram quando ofertas.json é atualizado."""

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
DEFAULT_DIRECT_OFFER_FILE = "/tmp/direct_offer.json"
SITE_OFERTAS_URL = "https://ofertas.vitorinolabs.site"
MERCADO_LIVRE_DOMAINS = (
    "mercadolivre.com",
    "mercadolivre.com.br",
    "meli.la",
)
AMAZON_DOMAINS = (
    "amazon.com.br",
    "amazon.com",
    "amzn.to",
    "link.amazon",
    "a.co",
)
SHOPEE_DOMAINS = (
    "shopee.com.br",
    "shope.ee",
)
CATEGORY_EMOJIS = {
    "tech & setup": "🖥️",
    "fitness & treino": "💪",
    "casa & garagem": "🏠",
    "beleza & cuidados": "✨",
}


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


def detectar_loja(offer: dict) -> str | None:
    """Valida a URL da oferta e retorna 'Mercado Livre', 'Amazon', 'Shopee' ou None."""
    raw_url = str(offer.get("url") or "").strip()
    if not raw_url:
        return None

    parsed = urllib.parse.urlparse(raw_url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        return None

    hostname = parsed.hostname.lower().rstrip(".")
    if _matches_domain(hostname, MERCADO_LIVRE_DOMAINS):
        return "Mercado Livre"
    if _matches_domain(hostname, AMAZON_DOMAINS):
        return "Amazon"
    if _matches_domain(hostname, SHOPEE_DOMAINS):
        return "Shopee"

    return None


def find_new_offers(
    current_offers: list[dict], previous_offers: list[dict]
) -> list[tuple[dict, str]]:
    """Retorna apenas ofertas recém-adicionadas de lojas permitidas comparando pelo campo id."""
    previous_ids = {
        str(item["id"])
        for item in previous_offers
        if isinstance(item, dict) and item.get("id")
    }

    seen_ids: set[str] = set()
    new_offers: list[tuple[dict, str]] = []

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

        loja = detectar_loja(offer)
        if loja is not None:
            new_offers.append((offer, loja))

    return new_offers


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


def format_message(offer: dict, loja: str | None = None) -> str:
    """Formata a mensagem HTML da oferta para envio ao Telegram."""
    loja_detectada = loja or detectar_loja(offer)
    target_url = str(offer.get("url") or "").strip()

    if loja_detectada == "Amazon":
        cta_header = "👇 <b>Confira a oferta na Amazon:</b>"
    elif loja_detectada == "Shopee":
        cta_header = "👇 <b>Confira a oferta na Shopee:</b>"
    else:
        cta_header = "👇 <b>Confira a oferta no Mercado Livre:</b>"

    titulo = html.escape(str(offer.get("titulo") or "").strip())
    descricao_resumida = html.escape(summarize_description(offer))
    bloco_preco = build_price_block(offer)
    url = html.escape(target_url)

    sections = [f"🔥 <b>{titulo}</b>"]
    if descricao_resumida:
        sections.append(descricao_resumida)
    if bloco_preco:
        sections.append(bloco_preco)
    sections.append(f"{cta_header}\n{url}")
    if loja_detectada == "Amazon":
        sections.append("<i>Preços e estoques podem variar.</i>")

    return "\n\n".join(sections)


def build_whatsapp_price_block(offer: dict) -> str:
    """Monta o bloco de preço e desconto com formatação nativa do WhatsApp."""
    preco_atual = parse_price(offer.get("preco_atual"))
    if preco_atual is None:
        return ""

    preco_original = parse_price(offer.get("preco_original"))
    preco_atual_fmt = format_price_brl(preco_atual)

    if preco_original is not None and preco_original > preco_atual:
        desconto = round((1 - preco_atual / preco_original) * 100)
        preco_original_fmt = format_price_brl(preco_original)
        return (
            f"❌ De: ~{preco_original_fmt}~\n"
            f"💰 *Por: {preco_atual_fmt}* "
            f"_({desconto}% OFF — valor conferido agora, sujeito a alteração)_"
        )

    return (
        f"💰 *Por: {preco_atual_fmt}* "
        "_(valor conferido agora, sujeito a alteração)_"
    )


def formatar_mensagem_whatsapp(offer: dict, loja: str | None = None) -> str:
    """Formata a oferta em texto puro com marcação nativa do WhatsApp para copiar e colar."""
    loja_detectada = loja or detectar_loja(offer)
    if loja_detectada == "Amazon":
        cta_header = "👇 *Confira essa oferta da Amazon no nosso site:*"
        url = SITE_OFERTAS_URL
    elif loja_detectada == "Shopee":
        cta_header = "👇 *Confira a oferta na Shopee:*"
        url = str(offer.get("url") or "").strip()
    else:
        cta_header = "👇 *Confira a oferta no Mercado Livre:*"
        url = str(offer.get("url") or "").strip()

    categoria = str(offer.get("categoria") or "").strip()
    emoji = CATEGORY_EMOJIS.get(categoria.lower(), "🔥")
    titulo = str(offer.get("titulo") or "").strip()
    descricao_resumida = summarize_description(offer)
    bloco_preco = build_whatsapp_price_block(offer)

    header = f"{emoji} *{titulo}*"
    if categoria:
        header = f"{header}\n🏷️ _{categoria}_"

    sections = [header]
    if descricao_resumida:
        sections.append(descricao_resumida)
    if bloco_preco:
        sections.append(bloco_preco)
    sections.append(f"{cta_header}\n{url}")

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


def send_telegram_message(
    bot_token: str,
    chat_id: str,
    message: str,
    parse_mode: str | None = "HTML",
) -> None:
    """Envia uma mensagem utilizando a API sendMessage do Telegram."""
    api_url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    params = {
        "chat_id": chat_id,
        "text": message,
    }
    if parse_mode:
        params["parse_mode"] = parse_mode

    payload = urllib.parse.urlencode(params).encode("utf-8")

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


def load_direct_offer(file_path: Path) -> list[tuple[dict, str]]:
    """Carrega uma oferta única para envio direto (sem depender do git diff de ofertas.json)."""
    with file_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, dict) or not data.get("id"):
        raise ValueError(f"{file_path} deve conter um objeto JSON de oferta válido com campo 'id'.")

    loja = detectar_loja(data)
    if loja is None:
        return []

    return [(data, loja)]


def main() -> int:
    direct_offer_path = Path(
        os.getenv("DIRECT_OFFER_FILE", "").strip() or DEFAULT_DIRECT_OFFER_FILE
    )

    if direct_offer_path.is_file():
        print(f"Modo envio direto: carregando oferta de {direct_offer_path}")
        new_offers = load_direct_offer(direct_offer_path)
    else:
        repo_root = Path(__file__).resolve().parent.parent
        ofertas_path = repo_root / OFERTAS_FILE

        current_offers = load_current_offers(ofertas_path)
        previous_offers = load_previous_offers(repo_root, OFERTAS_FILE)
        new_offers = find_new_offers(current_offers, previous_offers)

    if not new_offers:
        print("Não há ofertas novas do Mercado Livre, Amazon ou Shopee.")
        return 0

    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    admin_chat_id = os.getenv("TELEGRAM_ADMIN_CHAT_ID", "").strip()

    if not bot_token or not chat_id:
        print(
            "Erro: variáveis de ambiente TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID "
            "devem estar definidas.",
            file=sys.stderr,
        )
        return 1

    sent_ids: list[str] = []
    for offer, loja in new_offers:
        offer_id = str(offer["id"])
        message = format_message(offer, loja=loja)
        try:
            send_telegram_message(bot_token, chat_id, message, parse_mode="HTML")
        except RuntimeError as exc:
            print(redact_token(str(exc), bot_token), file=sys.stderr)
            return 1
        sent_ids.append(offer_id)
        print(f"Oferta enviada para o Telegram ({loja}): {offer_id}")

        if admin_chat_id:
            whatsapp_message = formatar_mensagem_whatsapp(offer, loja)
            try:
                send_telegram_message(
                    bot_token,
                    admin_chat_id,
                    whatsapp_message,
                    parse_mode=None,
                )
                print(
                    f"Cópia WhatsApp enviada para o chat privado ({loja}): {offer_id}"
                )
            except Exception as exc:
                safe_error = redact_token(str(exc), bot_token)
                print(
                    f"Aviso: falha ao enviar cópia WhatsApp para chat privado "
                    f"({offer_id}): {safe_error}",
                    file=sys.stderr,
                )

    print(f"IDs enviados: {', '.join(sent_ids)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

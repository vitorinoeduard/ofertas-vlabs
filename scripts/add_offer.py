#!/usr/bin/env python3
"""Adiciona uma nova oferta ao ofertas.json usando a API do Gemini para estruturar os dados."""

import http.client
import json
import math
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

OFERTAS_FILE = "ofertas.json"
DEFAULT_DIRECT_OFFER_FILE = "/tmp/direct_offer.json"
GEMINI_ENDPOINT = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "gemini-3.5-flash-lite:generateContent"
)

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
ALLOWED_CATEGORIES = (
    "Tech & Setup",
    "Fitness & Treino",
    "Casa & Garagem",
    "Beleza & Cuidados",
)


def _matches_domain(hostname: str, domains: tuple[str, ...]) -> bool:
    """Retorna True se o hostname corresponder exatamente ou for subdomínio permitido."""
    host = hostname.lower().rstrip(".")
    return any(host == domain or host.endswith(f".{domain}") for domain in domains)


def detectar_loja_url(raw_url: str) -> str | None:
    """Valida URL (http/https) e retorna 'Mercado Livre', 'Amazon', 'Shopee' ou None."""
    url = raw_url.strip()
    if not url:
        return None

    parsed = urllib.parse.urlparse(url)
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


def validate_image_url(raw_image: str) -> str:
    """Valida que a imagem é vazia, URL https:// válida ou caminho relativo seguro."""
    image = raw_image.strip()
    if not image:
        return ""

    if image.lower().startswith("https://"):
        parsed = urllib.parse.urlparse(image)
        if parsed.scheme.lower() == "https" and parsed.hostname:
            return image
        raise ValueError("URL de imagem HTTPS inválida.")

    if (
        image.startswith("//")
        or image.startswith("/")
        or ".." in image
        or "\\" in image
        or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", image)
    ):
        raise ValueError(
            "Imagem inválida: use uma URL https:// ou um caminho relativo seguro (ex: img/produto.png)."
        )

    return image


def redact_key(text: str, api_key: str) -> str:
    """Remove ocorrências da chave da API (bruta ou URL-encoded) de logs/erros."""
    if not api_key:
        return text
    redacted = text.replace(api_key, "[REDACTED]")
    encoded_key = urllib.parse.quote(api_key, safe="")
    if encoded_key != api_key:
        redacted = redacted.replace(encoded_key, "[REDACTED]")
    return redacted


def slugify(text: str, max_length: int = 60) -> str:
    """Converte texto em slug ASCII minúsculo separado por hifens."""
    normalized = unicodedata.normalize("NFKD", text)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")
    if len(slug) > max_length:
        slug = slug[:max_length].rstrip("-")
    return slug or "oferta"


def normalize_price(value: object) -> float | None:
    """Converte um preço numérico ou string monetária em float positivo, ou None."""
    if value is None or isinstance(value, bool):
        return None

    if isinstance(value, (int, float)):
        parsed = float(value)
        return round(parsed, 2) if math.isfinite(parsed) and parsed > 0 else None

    if not isinstance(value, str):
        return None

    cleaned = re.sub(r"^\s*R\$\s*", "", value.strip(), flags=re.IGNORECASE).replace(" ", "")
    if not cleaned:
        return None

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

    return round(parsed, 2) if math.isfinite(parsed) and parsed > 0 else None


def truncate_short_description(text: str, max_length: int = 140) -> str:
    """Garante descrição curta em até 140 caracteres sem quebrar palavras."""
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_length:
        return cleaned
    window = cleaned[: max_length + 1]
    if " " in window:
        truncated = window.rsplit(" ", 1)[0]
    else:
        truncated = cleaned[:max_length]
    return f"{truncated.rstrip(' ,;:-')}..."


def build_prompt(raw_text: str, category: str, loja: str) -> str:
    """Monta o prompt estruturado enviado ao Gemini."""
    return (
        "Você é um assistente de curadoria de ofertas em português do Brasil.\n"
        "Extraia e estruture os dados do anúncio abaixo em JSON estrito com exatamente estas chaves:\n"
        '- "id": slug curto, minúsculo, sem acentos e separado por hifens (ex: "fone-bluetooth-qcy-t13").\n'
        '- "titulo": título limpo, objetivo e atrativo do produto em português (sem emojis nem preço).\n'
        '- "preco_original": número float do preço original/cheio (ex: 299.90) ou null se não informado.\n'
        '- "preco_atual": número float do preço promocional/atual (ex: 199.90) ou null se não informado.\n'
        '- "descricao_curta": exatamente 1 frase objetiva destacando o principal benefício, com no máximo 140 caracteres.\n'
        '- "descricao": 2 a 3 frases completas em português descrevendo diferenciais e especificações do produto.\n\n'
        f"Loja: {loja}\n"
        f"Categoria: {category}\n"
        f"Texto do anúncio:\n{raw_text}\n"
    )


def call_gemini(api_key: str, raw_text: str, category: str, loja: str) -> dict:
    """Chama a API Gemini 2.5 Flash e retorna o objeto JSON estruturado da oferta."""
    payload_dict = {
        "contents": [
            {
                "parts": [
                    {"text": build_prompt(raw_text, category, loja)},
                ]
            }
        ],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.2,
            "responseSchema": {
                "type": "OBJECT",
                "properties": {
                    "id": {"type": "STRING"},
                    "titulo": {"type": "STRING"},
                    "preco_original": {"type": "NUMBER", "nullable": True},
                    "preco_atual": {"type": "NUMBER", "nullable": True},
                    "descricao_curta": {"type": "STRING"},
                    "descricao": {"type": "STRING"},
                },
                "required": [
                    "id",
                    "titulo",
                    "preco_original",
                    "preco_atual",
                    "descricao_curta",
                    "descricao",
                ],
            },
        },
    }

    payload = json.dumps(payload_dict, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        GEMINI_ENDPOINT,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
    )

    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            body = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        error_body = redact_key(
            exc.read().decode("utf-8", errors="replace"), api_key
        )
        raise RuntimeError(
            f"Erro HTTP {exc.code} ao chamar API do Gemini: {error_body}"
        ) from None
    except urllib.error.URLError as exc:
        reason = redact_key(str(exc.reason), api_key)
        raise RuntimeError(
            f"Erro de conexão ao chamar API do Gemini: {reason}"
        ) from None
    except (TimeoutError, http.client.HTTPException, OSError) as exc:
        details = redact_key(str(exc), api_key)
        raise RuntimeError(
            f"Falha de rede ao chamar API do Gemini: {details}"
        ) from None

    try:
        response_json = json.loads(body)
        candidates = response_json.get("candidates") or []
        parts = candidates[0]["content"]["parts"]
        raw_model_text = str(parts[0]["text"]).strip()
    except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
        safe_details = redact_key(str(exc), api_key)
        raise RuntimeError(
            f"Resposta inesperada da API do Gemini: {safe_details}"
        ) from None

    cleaned_json = re.sub(
        r"^```(?:json)?\s*|\s*```$", "", raw_model_text, flags=re.IGNORECASE
    ).strip()

    try:
        parsed_offer = json.loads(cleaned_json)
    except json.JSONDecodeError as exc:
        safe_details = redact_key(str(exc), api_key)
        raise RuntimeError(
            f"Gemini retornou JSON inválido: {safe_details}"
        ) from None

    if not isinstance(parsed_offer, dict):
        raise RuntimeError("Gemini não retornou um objeto JSON válido.")

    return parsed_offer


def ensure_unique_id(base_slug: str, existing_offers: list[dict]) -> str:
    """Garante um id único adicionando sufixo numérico se já existir em ofertas.json."""
    existing_ids = {
        str(item["id"])
        for item in existing_offers
        if isinstance(item, dict) and item.get("id")
    }
    if base_slug not in existing_ids:
        return base_slug

    counter = 2
    while f"{base_slug}-{counter}" in existing_ids:
        counter += 1
    return f"{base_slug}-{counter}"


def build_offer_entry(
    gemini_data: dict,
    *,
    existing_offers: list[dict],
    url: str,
    category: str,
    loja: str,
    highlight: str,
    image_url: str,
) -> dict:
    """Valida e monta o dicionário final da oferta a ser salvo em ofertas.json."""
    titulo = " ".join(str(gemini_data.get("titulo") or "").split())
    descricao = " ".join(str(gemini_data.get("descricao") or "").split())
    if not titulo or not descricao:
        raise RuntimeError("Gemini retornou título ou descrição vazios.")

    raw_short = str(gemini_data.get("descricao_curta") or "").strip()
    if raw_short:
        descricao_curta = truncate_short_description(raw_short, max_length=140)
    else:
        first_sentence = re.split(r"(?<=[.!?])(?:\s+|$)", descricao, maxsplit=1)[0]
        descricao_curta = truncate_short_description(first_sentence, max_length=140)

    raw_slug = str(gemini_data.get("id") or "").strip()
    base_slug = slugify(raw_slug or titulo)
    unique_id = ensure_unique_id(base_slug, existing_offers)

    preco_original = normalize_price(gemini_data.get("preco_original"))
    preco_atual = normalize_price(gemini_data.get("preco_atual"))

    entry: dict[str, object] = {
        "id": unique_id,
        "titulo": titulo,
        "categoria": category,
        "loja": loja,
        "destaque": highlight or "Oferta",
        "imagem": image_url,
        "descricao_curta": descricao_curta,
        "descricao": descricao,
    }
    if preco_original is not None:
        entry["preco_original"] = preco_original
    if preco_atual is not None:
        entry["preco_atual"] = preco_atual
    entry["url"] = url

    return entry


def main() -> int:
    offer_url = os.getenv("OFFER_URL", "").strip()
    offer_category = os.getenv("OFFER_CATEGORY", "").strip()
    offer_raw_text = os.getenv("OFFER_RAW_TEXT", "").strip()
    offer_highlight = os.getenv("OFFER_HIGHLIGHT", "").strip() or "Oferta"
    offer_image_raw = os.getenv("OFFER_IMAGE", "").strip()
    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
    direct_offer_path = Path(
        os.getenv("DIRECT_OFFER_FILE", "").strip() or DEFAULT_DIRECT_OFFER_FILE
    )

    if not offer_url or not offer_category or not offer_raw_text:
        print(
            "Erro: OFFER_URL, OFFER_CATEGORY e OFFER_RAW_TEXT são obrigatórios.",
            file=sys.stderr,
        )
        return 1

    if offer_category not in ALLOWED_CATEGORIES:
        print(
            f"Erro: categoria inválida '{offer_category}'. "
            f"Categorias permitidas: {', '.join(ALLOWED_CATEGORIES)}.",
            file=sys.stderr,
        )
        return 1

    loja = detectar_loja_url(offer_url)
    if loja is None:
        print(
            "Erro: OFFER_URL inválida ou domínio não permitido. "
            "Use um link http/https do Mercado Livre, Amazon ou Shopee.",
            file=sys.stderr,
        )
        return 1

    try:
        offer_image = validate_image_url(offer_image_raw)
    except ValueError as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1

    if not gemini_api_key:
        print("Erro: variável de ambiente GEMINI_API_KEY não definida.", file=sys.stderr)
        return 1

    repo_root = Path(__file__).resolve().parent.parent
    ofertas_path = repo_root / OFERTAS_FILE

    existing_offers: list[dict] = []
    if loja == "Amazon":
        try:
            with ofertas_path.open("r", encoding="utf-8") as f:
                existing_offers = json.load(f)
            if not isinstance(existing_offers, list):
                raise ValueError(f"{OFERTAS_FILE} deve conter uma lista JSON.")
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            print(f"Erro ao ler {OFERTAS_FILE}: {exc}", file=sys.stderr)
            return 1

    try:
        gemini_data = call_gemini(
            gemini_api_key, offer_raw_text, offer_category, loja
        )
        new_offer = build_offer_entry(
            gemini_data,
            existing_offers=existing_offers,
            url=offer_url,
            category=offer_category,
            loja=loja,
            highlight=offer_highlight,
            image_url=offer_image,
        )
    except Exception as exc:
        print(redact_key(str(exc), gemini_api_key), file=sys.stderr)
        return 1

    if loja == "Amazon":
        existing_offers.insert(0, new_offer)
        ofertas_path.write_text(
            json.dumps(existing_offers, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"Oferta da Amazon adicionada em {OFERTAS_FILE}: {new_offer['id']}")

    direct_offer_path.parent.mkdir(parents=True, exist_ok=True)
    direct_offer_path.write_text(
        json.dumps(new_offer, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(
        f"Oferta ({loja}) salva para envio no Telegram em {direct_offer_path}: "
        f"{new_offer['id']}"
    )

    return 0


if __name__ == "__main__":
    sys.exit(main())

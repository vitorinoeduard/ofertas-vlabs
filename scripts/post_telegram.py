#!/usr/bin/env python3
"""Posta novas ofertas do Mercado Livre no Telegram quando ofertas.json é atualizado."""

import html
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

OFERTAS_FILE = "ofertas.json"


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
            check=False,
        )
    except OSError as exc:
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


def is_mercado_livre(offer: dict) -> bool:
    """Retorna True apenas para ofertas do Mercado Livre, ignorando links da Amazon."""
    url = str(offer.get("url") or "").strip().lower()
    loja = str(offer.get("loja") or "").strip().lower()

    if "amazon." in url or "amzn.to" in url or loja == "amazon":
        return False

    return "mercadolivre" in url or "meli.la" in url or loja == "mercado livre"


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


def format_message(offer: dict) -> str:
    """Formata a mensagem HTML da oferta para envio ao Telegram."""
    titulo = html.escape(str(offer.get("titulo") or "").strip(), quote=False)
    descricao = html.escape(str(offer.get("descricao") or "").strip(), quote=False)
    categoria = html.escape(str(offer.get("categoria") or "").strip(), quote=False)
    url = html.escape(str(offer.get("url") or "").strip(), quote=False)

    return (
        f"🔥 <b>{titulo}</b>\n\n"
        f"{descricao}\n\n"
        f"🏷️ <i>Categoria: {categoria}</i>\n\n"
        f"👇 <b>Confira a oferta no Mercado Livre:</b>\n"
        f"{url}"
    )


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
        error_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"Erro HTTP {exc.code} ao chamar API do Telegram: {error_body}"
        ) from None
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Erro de conexão ao chamar API do Telegram: {exc.reason}"
        ) from None

    result = json.loads(body)
    if not result.get("ok"):
        raise RuntimeError(f"Resposta inválida da API do Telegram: {body}")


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
        send_telegram_message(bot_token, chat_id, message)
        sent_ids.append(offer_id)
        print(f"Oferta enviada para o Telegram: {offer_id}")

    print(f"IDs enviados: {', '.join(sent_ids)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

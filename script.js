const grid = document.getElementById("offers-grid");
const filtersContainer = document.getElementById("filters");
const privacyToggle = document.getElementById("privacy-toggle");
const privacyText = document.getElementById("privacy-text");

const MERCADO_LIVRE_DOMAINS = [
  "mercadolivre.com",
  "mercadolivre.com.br",
  "meli.la",
];

const AMAZON_DOMAINS = [
  "amazon.com",
  "amazon.com.br",
  "amzn.to",
  "amzn.com",
];

let allOffers = [];

if (privacyToggle && privacyText) {
  privacyToggle.addEventListener("click", (e) => {
    e.preventDefault();
    privacyText.classList.toggle("hidden");
  });
}

function isAllowedDomain(hostname, allowedDomains) {
  const host = (hostname || "").toLowerCase().replace(/\.$/, "");
  return allowedDomains.some(
    (domain) => host === domain || host.endsWith(`.${domain}`)
  );
}

function isAmazonHost(hostname) {
  const host = (hostname || "").toLowerCase().replace(/\.$/, "");
  return (
    isAllowedDomain(host, AMAZON_DOMAINS) ||
    host.startsWith("amazon.") ||
    host.includes(".amazon.")
  );
}

function getSafeOfferUrl(rawUrl) {
  if (typeof rawUrl !== "string") return null;
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;

  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === "https:" || parsed.protocol === "http:") {
      return parsed.href;
    }
  } catch {
    return null;
  }

  return null;
}

function getSafeImageUrl(rawSrc) {
  if (typeof rawSrc !== "string") return null;
  const trimmed = rawSrc.trim();
  if (!trimmed) return null;

  if (/^https?:\/\//i.test(trimmed)) {
    try {
      const parsed = new URL(trimmed);
      if (parsed.protocol === "https:" || parsed.protocol === "http:") {
        return parsed.href;
      }
    } catch {
      return null;
    }
    return null;
  }

  if (
    trimmed.startsWith("//") ||
    /^[a-zA-Z][a-zA-Z0-9+.-]*:/i.test(trimmed) ||
    trimmed.includes("..")
  ) {
    return null;
  }

  return trimmed;
}

function createStatusMessage(text) {
  const p = document.createElement("p");
  p.className = "status-msg";
  p.textContent = text;
  return p;
}

function createCard(offer) {
  const article = document.createElement("article");
  article.className = "card";
  if (offer.id) {
    article.id = String(offer.id);
  }

  const meta = document.createElement("div");
  meta.className = "card-meta";

  const badge = document.createElement("span");
  badge.className = "badge";
  badge.textContent = offer.categoria || "";

  const highlight = document.createElement("span");
  highlight.textContent = offer.destaque || "Curadoria";

  meta.append(badge, highlight);
  article.appendChild(meta);

  const safeImageUrl = getSafeImageUrl(offer.imagem);
  if (safeImageUrl) {
    const imgBox = document.createElement("div");
    imgBox.className = "card-img-box";

    const img = document.createElement("img");
    img.src = safeImageUrl;
    img.alt = offer.titulo || "";
    img.className = "card-img";
    img.loading = "lazy";

    imgBox.appendChild(img);
    article.appendChild(imgBox);
  }

  const title = document.createElement("h3");
  title.textContent = offer.titulo || "";
  article.appendChild(title);

  const description = document.createElement("p");
  description.textContent = offer.descricao || "";
  article.appendChild(description);

  const safeOfferUrl = getSafeOfferUrl(offer.url);
  const offerHostname = safeOfferUrl ? new URL(safeOfferUrl).hostname : "";
  const lojaNormalized =
    typeof offer.loja === "string" ? offer.loja.trim().toLowerCase() : "";

  // Define o texto do botão automaticamente pela loja ou pelo domínio validado
  const isMercadoLivre =
    !isAmazonHost(offerHostname) &&
    (lojaNormalized === "mercado livre" ||
      isAllowedDomain(offerHostname, MERCADO_LIVRE_DOMAINS));

  const ctaText = isMercadoLivre
    ? "Ver preço atualizado no Mercado Livre"
    : `Ver preço atualizado na ${offer.loja || "Amazon"}`;

  const link = document.createElement("a");
  link.className = "cta-btn";
  link.textContent = ctaText;

  if (safeOfferUrl) {
    link.href = safeOfferUrl;
    link.target = "_blank";
    link.rel = "noopener noreferrer nofollow sponsored";
  } else {
    link.setAttribute("aria-disabled", "true");
  }

  article.appendChild(link);
  return article;
}

function renderOffers(list) {
  grid.replaceChildren();

  if (!list.length) {
    grid.appendChild(createStatusMessage("Nenhuma oferta encontrada nesta categoria."));
    return;
  }

  list.forEach((offer) => grid.appendChild(createCard(offer)));
}

function renderFilters(offers) {
  const categories = [...new Set(offers.map((o) => o.categoria))];

  categories.forEach((category) => {
    const btn = document.createElement("button");
    btn.className = "filter-btn";
    btn.dataset.category = category;
    btn.textContent = category;
    filtersContainer.appendChild(btn);
  });

  filtersContainer.addEventListener("click", (e) => {
    const btn = e.target.closest(".filter-btn");
    if (!btn) return;

    document.querySelectorAll(".filter-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");

    const selected = btn.dataset.category;
    const filtered =
      selected === "todas"
        ? allOffers
        : allOffers.filter((o) => o.categoria === selected);

    renderOffers(filtered);
  });
}

async function init() {
  try {
    const response = await fetch("./ofertas.json");
    if (!response.ok) throw new Error("Erro ao carregar ofertas.json");

    allOffers = await response.json();
    renderFilters(allOffers);

    // Se abrir com ?id=nome-do-produto, exibe apenas aquela oferta no topo
    const params = new URLSearchParams(window.location.search);
    const targetId = params.get("id");

    if (targetId) {
      const specific = allOffers.filter((o) => o.id === targetId);
      renderOffers(specific.length ? specific : allOffers);
    } else {
      renderOffers(allOffers);
    }
  } catch (err) {
    grid.replaceChildren(
      createStatusMessage(
        "Não foi possível carregar as ofertas. Verifique se o site está rodando em um servidor local ou GitHub Pages."
      )
    );
    console.error(err);
  }
}

init();
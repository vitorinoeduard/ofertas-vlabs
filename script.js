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
  "amazon.com.br",
  "amazon.com",
  "amzn.to",
  "link.amazon",
  "a.co",
];

const SHOPEE_DOMAINS = [
  "shopee.com.br",
  "shope.ee",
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

function detectStoreFromHostname(hostname) {
  if (isAllowedDomain(hostname, MERCADO_LIVRE_DOMAINS)) {
    return "Mercado Livre";
  }
  if (isAllowedDomain(hostname, AMAZON_DOMAINS)) {
    return "Amazon";
  }
  if (isAllowedDomain(hostname, SHOPEE_DOMAINS)) {
    return "Shopee";
  }
  return null;
}

function getSafeOfferUrl(rawUrl) {
  if (typeof rawUrl !== "string") return null;
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;

  try {
    const parsed = new URL(trimmed);
    if (
      (parsed.protocol === "https:" || parsed.protocol === "http:") &&
      detectStoreFromHostname(parsed.hostname) !== null
    ) {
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
  const detectedStore = safeOfferUrl
    ? detectStoreFromHostname(new URL(safeOfferUrl).hostname)
    : null;

  let ctaText = "Oferta indisponível";
  if (detectedStore === "Mercado Livre") {
    ctaText = "Ver preço atualizado no Mercado Livre";
  } else if (detectedStore === "Amazon") {
    ctaText = "Ver preço atualizado na Amazon";
  } else if (detectedStore === "Shopee") {
    ctaText = "Ver preço atualizado na Shopee";
  }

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
  const existingCategories = new Set(
    Array.from(filtersContainer.querySelectorAll(".filter-btn")).map(
      (btn) => btn.dataset.category
    )
  );
  const categories = [...new Set(offers.map((o) => o.categoria).filter(Boolean))];

  categories.forEach((category) => {
    if (existingCategories.has(category)) return;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "filter-btn";
    btn.dataset.category = category;
    btn.textContent = category;
    filtersContainer.appendChild(btn);
    existingCategories.add(category);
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
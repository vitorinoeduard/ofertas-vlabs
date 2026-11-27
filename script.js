const grid = document.getElementById("offers-grid");
const filtersContainer = document.getElementById("filters");
const privacyToggle = document.getElementById("privacy-toggle");
const privacyText = document.getElementById("privacy-text");

let allOffers = [];

privacyToggle.addEventListener("click", (e) => {
  e.preventDefault();
  privacyText.classList.toggle("hidden");
});

function createCard(offer) {
  const article = document.createElement("article");
  article.className = "card";
  article.id = offer.id;

  const imgHtml = offer.imagem
    ? `<div class="card-img-box"><img src="${offer.imagem}" alt="${offer.titulo}" class="card-img" loading="lazy" /></div>`
    : "";

  // Define o texto do botão automaticamente pela loja ou pelo link
  const isMercadoLivre =
    offer.loja?.toLowerCase() === "mercado livre" ||
    offer.url.includes("mercadolivre") ||
    offer.url.includes("meli.la");

  const ctaText = isMercadoLivre
    ? "Ver preço atualizado no Mercado Livre"
    : `Ver preço atualizado na ${offer.loja || "Amazon"}`;

  article.innerHTML = `
    <div class="card-meta">
      <span class="badge">${offer.categoria}</span>
      <span>${offer.destaque || "Curadoria"}</span>
    </div>
    ${imgHtml}
    <h3>${offer.titulo}</h3>
    <p>${offer.descricao}</p>
    <a
      class="cta-btn"
      href="${offer.url}"
      target="_blank"
      rel="noopener noreferrer sponsored"
    >
      ${ctaText}
    </a>
  `;

  return article;
}
function renderOffers(list) {
  grid.innerHTML = "";

  if (!list.length) {
    grid.innerHTML = `<p class="status-msg">Nenhuma oferta encontrada nesta categoria.</p>`;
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
    grid.innerHTML = `<p class="status-msg">Não foi possível carregar as ofertas. Verifique se o site está rodando em um servidor local ou GitHub Pages.</p>`;
    console.error(err);
  }
}

init();
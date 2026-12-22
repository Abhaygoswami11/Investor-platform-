const listings = {
  startups: [
    {
      title: "Moss House",
      type: "Climate",
      text: "Circular building materials for lower-carbon neighbourhoods.",
      meta: "Seed · $180k",
      place: "London",
    },
    {
      title: "Wildwood Foods",
      type: "Consumer",
      text: "Plant-forward pantry staples made with regional ingredients.",
      meta: "Seed · $120k",
      place: "Austin",
    },
    {
      title: "Noma Health",
      type: "Health",
      text: "A simpler care coordination platform for small clinics.",
      meta: "Pre-seed · $90k",
      place: "Berlin",
    },
  ],
  freelancers: [
    {
      title: "Brand designer",
      type: "Design",
      text: "Create a distinctive identity for a climate-tech launch.",
      meta: "£3.5k · 3 weeks",
      place: "Remote",
    },
    {
      title: "Growth strategist",
      type: "Consumer",
      text: "Build a focused launch plan for a direct-to-consumer brand.",
      meta: "£2.8k · 4 weeks",
      place: "Hybrid",
    },
    {
      title: "Full-stack engineer",
      type: "Technology",
      text: "Ship the first version of a collaborative research product.",
      meta: "£5k · 6 weeks",
      place: "Remote",
    },
  ],
  investors: [
    {
      title: "Climate Angels",
      type: "Climate",
      text: "A network backing practical solutions from seed to Series A.",
      meta: "12 active deals",
      place: "Europe",
    },
    {
      title: "Northstar Syndicate",
      type: "Technology",
      text: "Independent investors supporting founder-led software teams.",
      meta: "28 members",
      place: "Global",
    },
    {
      title: "Goodkind Capital",
      type: "Consumer",
      text: "Long-term capital for brands improving everyday life.",
      meta: "Open now",
      place: "US + UK",
    },
  ],
};
let activeType = "startups";
const grid = document.querySelector("#listings");
let dataSource = listings;

function escapeHtml(value) {
  return String(value ?? "").replace(
    /[&<>"']/g,
    (character) =>
      ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;",
      })[character],
  );
}

async function render() {
  if (!grid) return;
  const search = (document.querySelector("#search")?.value || "").toLowerCase();
  const industry = document.querySelector("#industry")?.value || "all";
  const location = (document.querySelector("#location")?.value || "").trim();
  const stage = document.querySelector("#stage")?.value || "";
  const minBudget = document.querySelector("#min-budget")?.value || "";
  const maxBudget = document.querySelector("#max-budget")?.value || "";
  const currency = document.querySelector("#currency")?.value || "all";
  const params = new URLSearchParams({
    category: activeType,
    industry,
    q: search,
    location,
    stage,
    min_budget: minBudget,
    max_budget: maxBudget,
    currency,
  });
  try {
    const response = await fetch(`/api/opportunities?${params}`);
    if (response.ok) {
      const rows = await response.json();
      dataSource = {
        [activeType]: rows.map((item) => ({
          id: item.id,
          title: item.title,
          type: item.industry,
          text: item.description,
          meta: item.meta,
          place: item.location,
          isSaved: item.is_saved,
        })),
      };
    }
  } catch (error) {
    console.info("Using built-in dataset fallback", error);
  }
  const data = (dataSource[activeType] || []).filter((item) => {
    const matchesText = (item.title + " " + item.text + " " + item.place)
      .toLowerCase()
      .includes(search);
    const matchesLocation =
      !location || item.place.toLowerCase().includes(location.toLowerCase());
    const matchesStage =
      !stage || item.meta.toLowerCase().includes(stage.toLowerCase());
    const amountMatch = item.meta.match(
      /([$£€₹])\s*([\d,]+(?:\.\d+)?)\s*([kKmM]?)/,
    );
    const currencies = { $: "USD", "£": "GBP", "€": "EUR", "₹": "INR" };
    const amount = amountMatch
      ? Number(amountMatch[2].replace(/,/g, "")) *
        ({ "": 1, k: 1000, m: 1000000 }[amountMatch[3].toLowerCase()] || 1)
      : null;
    const matchesCurrency =
      currency === "all" ||
      (amountMatch && currencies[amountMatch[1]] === currency);
    const matchesMin =
      !minBudget || (amount !== null && amount >= Number(minBudget));
    const matchesMax =
      !maxBudget || (amount !== null && amount <= Number(maxBudget));
    return (
      matchesText &&
      matchesLocation &&
      matchesStage &&
      matchesCurrency &&
      matchesMin &&
      matchesMax &&
      (industry === "all" || item.type === industry)
    );
  });
  grid.innerHTML = data.length
    ? data
        .map(
          (item) =>
            `<article class="listing-card"><span class="listing-tag">${escapeHtml(item.type)}</span><h3>${escapeHtml(item.title)}</h3><p>${escapeHtml(item.text)}</p><div class="listing-meta"><span>${escapeHtml(item.meta)}</span><strong>${escapeHtml(item.place)}</strong></div>${item.id ? `<button class="button button-small save-opportunity" type="button" data-opportunity-id="${item.id}" aria-pressed="${item.isSaved ? "true" : "false"}">${item.isSaved ? "Saved" : "Save opportunity"}</button>` : ""}</article>`,
        )
        .join("")
    : '<article class="listing-card"><h3>No matches yet</h3><p>Try another search or industry filter.</p></article>';
  const count = document.querySelector("#result-count");
  if (count)
    count.textContent = `Showing ${data.length} ${data.length === 1 ? "opportunity" : "opportunities"}`;
}
document.querySelectorAll(".tab").forEach((tab) =>
  tab.addEventListener("click", () => {
    document
      .querySelectorAll(".tab")
      .forEach((t) => t.setAttribute("aria-selected", "false"));
    tab.setAttribute("aria-selected", "true");
    activeType = tab.dataset.type;
    render();
  }),
);
document.querySelector("#search")?.addEventListener("input", render);
document.querySelector("#industry")?.addEventListener("change", render);
document.querySelector("#location")?.addEventListener("input", render);
document.querySelector("#stage")?.addEventListener("change", render);
document.querySelector("#min-budget")?.addEventListener("input", render);
document.querySelector("#max-budget")?.addEventListener("input", render);
document.querySelector("#currency")?.addEventListener("change", render);
grid?.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-opportunity-id]");
  if (!button) return;
  button.disabled = true;
  const saved = button.getAttribute("aria-pressed") === "true";
  try {
    const response = await fetch(
      saved ? "/api/saved-opportunities/remove" : "/api/saved-opportunities",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          opportunity_id: Number(button.dataset.opportunityId),
        }),
      },
    );
    const result = await response.json();
    if (!response.ok)
      throw new Error(result.error || "Could not save this opportunity.");
    button.setAttribute("aria-pressed", saved ? "false" : "true");
    button.textContent = saved ? "Save opportunity" : "Saved";
  } catch (error) {
    const count = document.querySelector("#result-count");
    if (count) {
      count.textContent =
        error instanceof Error && error.message === "Log in to use this feature"
          ? "Log in to save opportunities."
          : error instanceof Error
            ? error.message
            : "Could not save this opportunity.";
    }
  } finally {
    button.disabled = false;
  }
});
render();
const menu = document.querySelector(".menu-toggle");
const nav = document.querySelector(".nav-links");
menu?.addEventListener("click", () => {
  const open = nav.classList.toggle("open");
  menu.setAttribute("aria-expanded", open ? "true" : "false");
});
const modal = document.querySelector("#modal-backdrop");
document.querySelectorAll('[data-open="join"]').forEach((button) =>
  button.addEventListener("click", (event) => {
    event.preventDefault();
    modal?.classList.add("open");
    document.querySelector("#role")?.focus();
  }),
);
document
  .querySelector(".modal-close")
  ?.addEventListener("click", () => modal?.classList.remove("open"));
modal?.addEventListener("click", (event) => {
  if (event.target === modal) modal.classList.remove("open");
});
document
  .querySelector("#join-form")
  ?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const role = document.querySelector("#role")?.value || "";
    const email =
      event.currentTarget.querySelector('input[type="email"]')?.value || "";
    try {
      const response = await fetch("/api/invitations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ role, email }),
      });
      if (!response.ok) throw new Error("Could not save invitation");
    } catch (error) {
      console.error(error);
    }
    document.querySelector("#form-message")?.classList.add("show");
  });
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") modal?.classList.remove("open");
});

const filterForm = document.querySelector("#freelancer-filter-form");
const results = document.querySelector("#freelancer-results");
const feedback = document.querySelector("#freelancer-feedback");

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, character => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  })[character]);
}

function availabilityLabel(status) {
  return {
    available: "Taking projects",
    busy: "Limited capacity",
    unavailable: "Not taking projects"
  }[status] || status;
}

function formatAvailabilityDate(value) {
  const date = new Date(`${value}T00:00:00`);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString();
}

function showLoginPrompt(message) {
  results.innerHTML = `<p class="freelancer-empty">${escapeHtml(message)} <a class="freelancer-login-link" href="login.html">Log in</a>, then return here to browse.</p>`;
}

async function loadFreelancers(event) {
  if (event) event.preventDefault();
  feedback.textContent = "";
  const filters = new URLSearchParams(new FormData(filterForm));
  results.innerHTML = '<p class="freelancer-empty">Searching freelancer profiles…</p>';
  try {
    const response = await fetch(`/api/freelancers?${filters.toString()}`);
    const profiles = await response.json();
    if (response.status === 401) {
      showLoginPrompt(profiles.error || "Sign in to browse freelancer profiles.");
      return;
    }
    if (!response.ok) throw new Error(profiles.error || "Could not search freelancer profiles.");
    if (!profiles.length) {
      results.innerHTML = '<p class="freelancer-empty">No freelancers match those filters. Try another skill or availability.</p>';
      return;
    }

    results.innerHTML = profiles.map(profile => `<article class="freelancer-card">
      <span class="status-pill ${escapeHtml(profile.work_status)}">${escapeHtml(availabilityLabel(profile.work_status))}</span>
      <h3>${escapeHtml(profile.email)}</h3>
      <p>${profile.available_from ? `Available from ${escapeHtml(formatAvailabilityDate(profile.available_from))}` : profile.work_status === "available" ? "Can start now" : "Start date not listed"}</p>
      <p>${profile.hours_per_week ? `${escapeHtml(profile.hours_per_week)} hours per week` : "Weekly capacity not listed"}</p>
      <p>${escapeHtml(profile.skills || "Skills not listed yet.")}</p>
      <button class="button" type="button" data-request-email="${escapeHtml(profile.email)}" data-request-skills="${escapeHtml(profile.skills)}">Request introduction</button>
    </article>`).join("");
    feedback.textContent = `Showing ${profiles.length} freelancer${profiles.length === 1 ? "" : "s"}.`;
  } catch (error) {
    results.innerHTML = '<p class="freelancer-empty">Freelancer profiles could not be loaded. Please try again.</p>';
    feedback.textContent = error instanceof Error ? error.message : "Could not connect to the server.";
  }
}

filterForm.addEventListener("submit", loadFreelancers);
document.querySelector("#freelancer-reset").addEventListener("click", () => {
  filterForm.reset();
  loadFreelancers();
});

results.addEventListener("click", async event => {
  const button = event.target.closest("[data-request-email]");
  if (!button) return;
  button.disabled = true;
  feedback.textContent = "";
  try {
    const response = await fetch("/api/requests", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        email: button.dataset.requestEmail,
        title: "Freelancer introduction",
        message: `I'd like to discuss a project related to your skills: ${button.dataset.requestSkills || "your listed skills"}.`
      })
    });
    const result = await response.json();
    if (response.status === 401) {
      showLoginPrompt(result.error || "Sign in before requesting an introduction.");
      return;
    }
    if (!response.ok) throw new Error(result.error || "Could not send the introduction request.");
    button.textContent = "Request sent";
    feedback.textContent = "Request sent. You can follow its status from your dashboard.";
  } catch (error) {
    feedback.textContent = error instanceof Error ? error.message : "Could not connect to the server.";
    button.disabled = false;
  }
});

loadFreelancers();

const dashboardMessage = document.querySelector("#dashboard-message");
const requestForm = document.querySelector("#request-form");
const meetingForm = document.querySelector("#meeting-form");

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, character => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;"
  })[character]);
}

function showMessage(element, text, isError = false) {
  element.textContent = text;
  element.classList.toggle("error", isError);
  if (element === dashboardMessage) element.classList.add("show");
}

async function apiRequest(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...options.headers
    }
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "The request could not be completed.");
  return result;
}

function statusPill(status) {
  return `<span class="status-pill ${escapeHtml(status)}">${escapeHtml(status)}</span>`;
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

function formatDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function renderRequests(requests) {
  const list = document.querySelector("#request-list");
  if (!requests.length) {
    list.innerHTML = '<p class="empty-state">No requests yet. Send a request to start a conversation.</p>';
    return;
  }
  list.innerHTML = requests.map(item => {
    const sentByMe = item.is_sender;
    const otherEmail = sentByMe ? item.recipient_email : item.sender_email;
    const otherRole = sentByMe ? item.recipient_role : item.sender_role;
    const actions = !sentByMe && item.status === "pending"
      ? `<div class="dashboard-actions"><button type="button" data-action="request" data-status="accepted" data-id="${item.id}">Accept</button><button type="button" data-action="request" data-status="declined" data-id="${item.id}">Decline</button></div>`
      : "";
    return `<article class="dashboard-item">
      <h3>${escapeHtml(item.title)}</h3>
      <p>${escapeHtml(item.message || "No message included.")}</p>
      <div class="dashboard-item-meta"><span>${sentByMe ? "To" : "From"} ${escapeHtml(otherEmail)} · ${escapeHtml(otherRole)}</span><span>${escapeHtml(formatDate(item.created_at))}</span>${statusPill(item.status)}</div>
      ${actions}
    </article>`;
  }).join("");
}

function renderMeetings(meetings) {
  const list = document.querySelector("#meeting-list");
  if (!meetings.length) {
    list.innerHTML = '<p class="empty-state">No meetings scheduled or proposed yet.</p>';
    return;
  }
  list.innerHTML = meetings.map(item => {
    const actions = !item.is_organizer && item.status === "pending"
      ? `<div class="dashboard-actions"><button type="button" data-action="meeting" data-status="accepted" data-id="${item.id}">Accept</button><button type="button" data-action="meeting" data-status="declined" data-id="${item.id}">Decline</button></div>`
      : "";
    return `<article class="dashboard-item">
      <h3>${escapeHtml(item.purpose)}</h3>
      <p>${item.is_organizer ? "Invitee" : "Organizer"}: ${escapeHtml(item.is_organizer ? item.invitee_email : item.organizer_email)}</p>
      <div class="dashboard-item-meta"><span>${escapeHtml(formatDate(item.scheduled_at))}</span>${statusPill(item.status)}</div>
      ${actions}
    </article>`;
  }).join("");
}

function renderInvestorDemands(demands) {
  const list = document.querySelector("#investor-demand-list");
  if (!demands.length) {
    list.innerHTML = '<p class="empty-state">No investor demands have been shared yet.</p>';
    return;
  }
  list.innerHTML = demands.map(item => {
    const hasBudget = item.min_ticket !== null || item.max_ticket !== null;
    const range = hasBudget
      ? `${item.min_ticket ?? "No minimum"} – ${item.max_ticket ?? "No maximum"}`
      : "Ticket range not specified";
    return `<article class="profile-card">
      <h4>${escapeHtml(item.email)}</h4>
      <p>${escapeHtml(item.industries || "Industries not specified")}</p>
      <p>${escapeHtml(item.funding_stage || "Stage not specified")} · ${escapeHtml(range)}</p>
    </article>`;
  }).join("");
}

function renderFreelancerStatuses(profiles) {
  const list = document.querySelector("#freelancer-status-list");
  if (!profiles.length) {
    list.innerHTML = '<p class="empty-state">No freelancer profiles have been shared yet.</p>';
    return;
  }
  list.innerHTML = profiles.map(item => `<article class="profile-card">
    <h4>${escapeHtml(item.email)}</h4>
    <span class="status-pill ${escapeHtml(item.work_status)}">${escapeHtml(availabilityLabel(item.work_status))}</span>
    <p>${item.available_from ? `Available from ${escapeHtml(formatAvailabilityDate(item.available_from))}` : item.work_status === "available" ? "Can start now" : "Start date not listed"}</p>
    <p>${item.hours_per_week ? `${escapeHtml(item.hours_per_week)} hours per week` : "Weekly capacity not listed"}</p>
    <p>${escapeHtml(item.skills || "Skills not specified")}</p>
  </article>`).join("");
}

function setFormValue(form, name, value) {
  if (value !== null && value !== undefined) form.elements.namedItem(name).value = value;
}

async function loadDashboard() {
  dashboardMessage.classList.remove("show", "error");
  const data = await apiRequest("/api/dashboard");
  const { user, requests, meetings } = data;
  document.querySelector("#welcome-heading").textContent = `Welcome, ${user.email}`;
  document.querySelector("#account-summary").textContent = `Signed in as ${user.role.replace(/_/g, " ")}.`;

  const waitingForMe = requests.filter(item => !item.is_sender && item.status === "pending").length
    + meetings.filter(item => !item.is_organizer && item.status === "pending").length;
  document.querySelector("#request-total").textContent = requests.length;
  document.querySelector("#meeting-total").textContent = meetings.length;
  document.querySelector("#response-total").textContent = waitingForMe;

  renderRequests(requests);
  renderMeetings(meetings);
  renderInvestorDemands(data.investor_demands);
  renderFreelancerStatuses(data.freelancer_profiles);

  const investorForm = document.querySelector("#investor-form");
  investorForm.hidden = user.role !== "investor";
  if (user.role === "investor") {
    if (data.my_investor_demand) {
      Object.entries(data.my_investor_demand).forEach(([name, value]) => setFormValue(investorForm, name, value));
    }
  }
  const freelancerForm = document.querySelector("#freelancer-form");
  freelancerForm.hidden = user.role !== "freelancer";
  if (user.role === "freelancer") {
    if (data.my_freelancer_profile) {
      Object.entries(data.my_freelancer_profile).forEach(([name, value]) => setFormValue(freelancerForm, name, value));
    }
  }
}

async function submitForm(form, path, feedback, successMessage) {
  const submit = form.querySelector('button[type="submit"]');
  submit.disabled = true;
  feedback.textContent = "";
  feedback.classList.remove("error");
  try {
    const payload = Object.fromEntries(new FormData(form));
    if (payload.min_ticket !== undefined) {
      payload.min_ticket = payload.min_ticket === "" ? null : Number(payload.min_ticket);
      payload.max_ticket = payload.max_ticket === "" ? null : Number(payload.max_ticket);
    }
    if (payload.hours_per_week !== undefined) {
      payload.hours_per_week = payload.hours_per_week === "" ? null : Number(payload.hours_per_week);
    }
    await apiRequest(path, { method: "POST", body: JSON.stringify(payload) });
    form.reset();
    await loadDashboard();
    showMessage(feedback, successMessage);
  } catch (error) {
    showMessage(feedback, error instanceof Error ? error.message : "Could not connect to the server.", true);
  } finally {
    submit.disabled = false;
  }
}

requestForm.addEventListener("submit", event => {
  event.preventDefault();
  submitForm(requestForm, "/api/requests", document.querySelector("#request-feedback"), "Request sent.");
});

meetingForm.addEventListener("submit", event => {
  event.preventDefault();
  submitForm(meetingForm, "/api/meetings", document.querySelector("#meeting-feedback"), "Meeting proposal sent.");
});

document.querySelector("#investor-form").addEventListener("submit", event => {
  event.preventDefault();
  const form = event.currentTarget;
  submitForm(form, "/api/investor-demand", document.querySelector("#investor-feedback"), "Investment demand saved.");
});

document.querySelector("#freelancer-form").addEventListener("submit", event => {
  event.preventDefault();
  const form = event.currentTarget;
  submitForm(form, "/api/freelancer-status", document.querySelector("#freelancer-feedback"), "Work status saved.");
});

document.addEventListener("click", async event => {
  const button = event.target.closest("[data-action]");
  if (!button) return;
  button.disabled = true;
  try {
    const action = button.dataset.action;
    const payload = {
      status: button.dataset.status,
      [action === "request" ? "request_id" : "meeting_id"]: Number(button.dataset.id)
    };
    await apiRequest(`/api/${action === "request" ? "requests" : "meetings"}/status`, {
      method: "POST",
      body: JSON.stringify(payload)
    });
    await loadDashboard();
  } catch (error) {
    showMessage(dashboardMessage, error instanceof Error ? error.message : "Could not update status.", true);
  } finally {
    button.disabled = false;
  }
});

document.querySelector("#logout-button").addEventListener("click", async event => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    await apiRequest("/api/logout", { method: "POST" });
    window.location.assign("login.html");
  } catch (error) {
    showMessage(dashboardMessage, error instanceof Error ? error.message : "Could not log out.", true);
    button.disabled = false;
  }
});

loadDashboard().catch(error => {
  if (error instanceof Error && error.message === "Not logged in") {
    window.location.assign("login.html");
    return;
  }
  showMessage(dashboardMessage, error instanceof Error ? error.message : "Could not load your dashboard.", true);
});

const profileForm = document.querySelector("#profile-form");
const profileFeedback = document.querySelector("#profile-feedback");
const recommendationList = document.querySelector("#recommendation-list");
const savedOpportunityList = document.querySelector("#saved-opportunity-list");
const notificationList = document.querySelector("#notification-list");
const notificationFeedback = document.querySelector("#notification-feedback");
const profileSearchForm = document.querySelector("#profile-search-form");
const profileDirectory = document.querySelector("#profile-directory");
const directoryFeedback = document.querySelector("#directory-feedback");
const messagePartner = document.querySelector("#message-partner");
const messageList = document.querySelector("#message-list");
const messageForm = document.querySelector("#message-form");
const messageFeedback = document.querySelector("#message-feedback");
const verificationForm = document.querySelector("#verification-form");
const verificationFeedback = document.querySelector("#verification-feedback");
const dealRoomPanel = document.querySelector("#deal-room-panel");
const dealRoomForm = document.querySelector("#deal-room-form");
const dealRoomList = document.querySelector("#deal-room-list");
const dealRoomFeedback = document.querySelector("#deal-room-feedback");
const moderationPanel = document.querySelector("#moderation-panel");
const moderationList = document.querySelector("#moderation-list");
const moderationFeedback = document.querySelector("#moderation-feedback");

let currentUser;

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

function formatPlatformDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

async function featureRequest(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...options.headers,
    },
  });
  const result = await response.json();
  if (!response.ok) {
    throw new Error(result.error || "The request could not be completed.");
  }
  return result;
}

function feedback(element, message, isError = false) {
  if (!element) return;
  element.textContent = message;
  element.classList.toggle("error", isError);
}

function opportunityCard(item, saved = false) {
  const saveButton = saved
    ? `<button type="button" data-unsave-opportunity="${item.id}">Remove saved</button>`
    : `<button type="button" data-save-opportunity="${item.id}" ${item.is_saved ? "disabled" : ""}>${item.is_saved ? "Saved" : "Save opportunity"}</button>`;
  return `<article class="platform-card">
    <span class="listing-tag">${escapeHtml(item.industry || item.category)}</span>
    <h3>${escapeHtml(item.title)}</h3>
    <p>${escapeHtml(item.description)}</p>
    <p>${escapeHtml(item.meta)} · ${escapeHtml(item.location)}</p>
    ${item.match_reason ? `<p>${escapeHtml(item.match_reason)}</p>` : ""}
    <div class="platform-card-actions">${saveButton}</div>
  </article>`;
}

async function loadProfile() {
  const { profile } = await featureRequest("/api/profile");
  for (const [name, value] of Object.entries(profile)) {
    if (name === "verification_status") continue;
    profileForm.elements.namedItem(name).value = value || "";
  }
  const badge = document.querySelector("#profile-verification-badge");
  const status = profile.verification_status || "unverified";
  badge.textContent = status[0].toUpperCase() + status.slice(1);
  badge.className = `status-pill ${status === "verified" ? "platform-verified" : status === "pending" ? "platform-pending" : status === "rejected" ? "platform-rejected" : ""}`;
  document.querySelector("#verification-copy").textContent =
    status === "verified"
      ? "Your profile has been verified by the site moderator."
      : status === "pending"
        ? "Your verification request is waiting for moderator review."
        : status === "rejected"
          ? "Your request was not approved. You can update your profile and submit again."
          : "Request a review from the site moderator. Verification is reviewed manually.";
  verificationForm.hidden = status === "verified" || status === "pending";
}

async function loadRecommendations() {
  const opportunities = await featureRequest("/api/recommendations");
  recommendationList.innerHTML = opportunities.length
    ? opportunities.map((item) => opportunityCard(item)).join("")
    : '<p class="empty-state">No recommendations yet. Add interests to your profile to get started.</p>';
}

async function loadSavedOpportunities() {
  const opportunities = await featureRequest("/api/saved-opportunities");
  savedOpportunityList.innerHTML = opportunities.length
    ? opportunities.map((item) => opportunityCard(item, true)).join("")
    : '<p class="empty-state">You haven’t saved any opportunities yet.</p>';
}

async function loadNotifications() {
  const data = await featureRequest("/api/notifications");
  notificationList.innerHTML = data.notifications.length
    ? data.notifications
        .map(
          (
            item,
          ) => `<article class="platform-notification ${item.read_at ? "" : "unread"}">
        <p>${escapeHtml(item.message)}</p>
        <span class="platform-date">${escapeHtml(formatPlatformDate(item.created_at))}</span>
        ${item.read_at ? "" : `<button class="text-link" type="button" data-read-notification="${item.id}">Mark read</button>`}
      </article>`,
        )
        .join("")
    : '<p class="empty-state">You’re all caught up. New activity will appear here.</p>';
  const markAllButton = document.querySelector("#mark-notifications-read");
  markAllButton.disabled = data.unread_count === 0;
  markAllButton.textContent = data.unread_count
    ? `Mark all read (${data.unread_count})`
    : "All caught up";
}

async function loadDirectory(event) {
  if (event) event.preventDefault();
  const params = new URLSearchParams(new FormData(profileSearchForm));
  profileDirectory.innerHTML = '<p class="empty-state">Searching profiles…</p>';
  const profiles = await featureRequest(`/api/profiles?${params}`);
  profileDirectory.innerHTML = profiles.length
    ? profiles
        .map(
          (profile) => `<article class="platform-card">
        <span class="status-pill ${profile.verification_status === "verified" ? "platform-verified" : ""}">${profile.verification_status === "verified" ? "Verified" : escapeHtml(profile.role)}</span>
        <h3>${escapeHtml(profile.display_name || profile.organization || profile.email)}</h3>
        <p>${escapeHtml(profile.organization || profile.email)} · ${escapeHtml(profile.location || "Location not listed")}</p>
        <p>${escapeHtml(profile.bio || "Profile details coming soon.")}</p>
        <p><strong>Interests:</strong> ${escapeHtml(profile.industries || "Not listed")}<br><strong>Skills:</strong> ${escapeHtml(profile.skills || "Not listed")}</p>
        ${profile.website ? `<p><a href="${escapeHtml(profile.website)}" target="_blank" rel="noopener noreferrer">Website ↗</a></p>` : ""}
        <div class="platform-card-actions">
          <button type="button" data-introduce-user="${profile.user_id}" data-email="${escapeHtml(profile.email)}">Request introduction</button>
          <button type="button" data-report-user="${profile.user_id}">Report profile</button>
        </div>
      </article>`,
        )
        .join("")
    : '<p class="empty-state">No profiles match those filters yet.</p>';
  feedback(
    directoryFeedback,
    `${profiles.length} profile${profiles.length === 1 ? "" : "s"} found.`,
  );
}

async function loadConversations() {
  const conversations = await featureRequest("/api/messages");
  messagePartner.innerHTML = conversations.length
    ? conversations
        .map(
          (item) =>
            `<option value="${item.user_id}">${escapeHtml(item.display_name || item.email)}${item.unread_count ? ` (${item.unread_count} unread)` : ""}</option>`,
        )
        .join("")
    : '<option value="">No accepted connections yet</option>';
  messagePartner.disabled = conversations.length === 0;
  messageForm.querySelector('button[type="submit"]').disabled =
    conversations.length === 0;
  if (conversations.length) {
    await loadConversation();
  } else {
    messageList.innerHTML =
      '<p class="empty-state">Accept a connection request before messaging.</p>';
  }
}

async function loadConversation() {
  const partnerId = messagePartner.value;
  if (!partnerId) return;
  const messages = await featureRequest(
    `/api/messages?with=${encodeURIComponent(partnerId)}`,
  );
  messageList.innerHTML = messages.length
    ? messages
        .map(
          (
            item,
          ) => `<article class="thread-message ${item.sender_id === currentUser.id ? "mine" : ""}">
        <p>${escapeHtml(item.message)}</p>
        <time>${escapeHtml(formatPlatformDate(item.created_at))}</time>
      </article>`,
        )
        .join("")
    : '<p class="empty-state">Start the conversation with a message.</p>';
  messageList.scrollTop = messageList.scrollHeight;
  await loadNotifications();
}

async function loadDealRooms() {
  const rooms = await featureRequest("/api/deal-rooms");
  dealRoomList.innerHTML = rooms.length
    ? rooms
        .map(
          (room) => `<article class="platform-card">
        <span class="listing-tag">${escapeHtml(room.funding_stage || "Startup")}</span>
        <h3>${escapeHtml(room.display_name || room.email)}</h3>
        <p>${escapeHtml(room.public_summary)}</p>
        ${
          room.can_view_details
            ? `<div class="platform-detail">
              <p><strong>Business model:</strong> ${escapeHtml(room.business_model || "Not shared")}</p>
              <p><strong>Traction:</strong> ${escapeHtml(room.traction || "Not shared")}</p>
              <p><strong>Funding goal:</strong> ${escapeHtml(room.funding_goal || "Not shared")}</p>
            </div>`
            : "<p>Connect with the founder to unlock private deal-room details.</p>"
        }
        ${room.user_id === currentUser.id ? "" : `<div class="platform-card-actions"><button type="button" data-introduce-user="${room.user_id}" data-email="${escapeHtml(room.email)}">Request introduction</button></div>`}
      </article>`,
        )
        .join("")
    : '<p class="empty-state">No startup deal rooms have been shared yet.</p>';
  const ownRoom = rooms.find((room) => room.user_id === currentUser.id);
  if (ownRoom) {
    for (const field of [
      "public_summary",
      "business_model",
      "traction",
      "funding_stage",
      "funding_goal",
    ]) {
      dealRoomForm.elements.namedItem(field).value = ownRoom[field] || "";
    }
  }
}

async function loadModeration() {
  if (!currentUser.is_admin) return;
  moderationPanel.hidden = false;
  const data = await featureRequest("/api/admin/moderation");
  const cards = [
    ...data.verifications.map(
      (item) => `<article class="platform-card">
      <span class="listing-tag">Verification request</span>
      <h3>${escapeHtml(item.email)}</h3>
      <p>${escapeHtml(item.note || "No context provided.")}</p>
      <div class="platform-card-actions">
        <button type="button" data-moderate="verification" data-id="${item.id}" data-decision="approved">Approve</button>
        <button type="button" data-moderate="verification" data-id="${item.id}" data-decision="rejected">Reject</button>
      </div>
    </article>`,
    ),
    ...data.reports.map(
      (item) => `<article class="platform-card">
      <span class="listing-tag">Profile report</span>
      <h3>${escapeHtml(item.reported_email)}</h3>
      <p>Reported by ${escapeHtml(item.reporter_email)}: ${escapeHtml(item.reason)}</p>
      <div class="platform-card-actions">
        <button type="button" data-moderate="report" data-id="${item.id}" data-decision="resolved">Resolve</button>
        <button type="button" data-moderate="report" data-id="${item.id}" data-decision="dismissed">Dismiss</button>
      </div>
    </article>`,
    ),
  ];
  moderationList.innerHTML = cards.length
    ? cards.join("")
    : '<p class="empty-state">The moderation queue is clear.</p>';
}

async function submitPlatformForm(form, path, feedbackElement, successMessage) {
  const button = form.querySelector('button[type="submit"]');
  button.disabled = true;
  feedback(feedbackElement, "");
  try {
    await featureRequest(path, {
      method: "POST",
      body: JSON.stringify(Object.fromEntries(new FormData(form))),
    });
    feedback(feedbackElement, successMessage);
    return true;
  } catch (error) {
    feedback(
      feedbackElement,
      error instanceof Error ? error.message : "The request failed.",
      true,
    );
    return false;
  } finally {
    button.disabled = false;
  }
}

profileForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (
    await submitPlatformForm(
      profileForm,
      "/api/profile",
      profileFeedback,
      "Profile saved.",
    )
  ) {
    await Promise.all([loadDirectory(), loadRecommendations()]);
  }
});

document
  .querySelector("#mark-notifications-read")
  .addEventListener("click", async (event) => {
    event.currentTarget.disabled = true;
    try {
      await featureRequest("/api/notifications/read", {
        method: "POST",
        body: JSON.stringify({}),
      });
      await loadNotifications();
    } catch (error) {
      feedback(
        notificationFeedback,
        error instanceof Error
          ? error.message
          : "Could not update notifications.",
        true,
      );
    }
  });

notificationList.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-read-notification]");
  if (!button) return;
  button.disabled = true;
  try {
    await featureRequest("/api/notifications/read", {
      method: "POST",
      body: JSON.stringify({
        notification_id: Number(button.dataset.readNotification),
      }),
    });
    await loadNotifications();
  } catch (error) {
    feedback(
      notificationFeedback,
      error instanceof Error ? error.message : "Could not update notification.",
      true,
    );
  }
});

profileSearchForm.addEventListener("submit", async (event) => {
  try {
    await loadDirectory(event);
  } catch (error) {
    feedback(
      directoryFeedback,
      error instanceof Error ? error.message : "Could not search profiles.",
      true,
    );
  }
});

profileDirectory.addEventListener("click", async (event) => {
  const introduceButton = event.target.closest("[data-introduce-user]");
  const reportButton = event.target.closest("[data-report-user]");
  if (introduceButton) {
    introduceButton.disabled = true;
    try {
      await featureRequest("/api/requests", {
        method: "POST",
        body: JSON.stringify({
          email: introduceButton.dataset.email,
          title: "Profile introduction",
          message: "I would like to connect and learn more about your work.",
        }),
      });
      feedback(directoryFeedback, "Introduction request sent.");
      await loadNotifications();
    } catch (error) {
      feedback(
        directoryFeedback,
        error instanceof Error ? error.message : "Could not send request.",
        true,
      );
      introduceButton.disabled = false;
    }
    return;
  }
  if (reportButton) {
    const reason = window.prompt(
      "Briefly explain why you are reporting this profile:",
    );
    if (!reason) return;
    reportButton.disabled = true;
    try {
      await featureRequest("/api/reports", {
        method: "POST",
        body: JSON.stringify({
          reported_user_id: Number(reportButton.dataset.reportUser),
          reason,
        }),
      });
      feedback(directoryFeedback, "Report sent to the moderator.");
    } catch (error) {
      feedback(
        directoryFeedback,
        error instanceof Error ? error.message : "Could not report profile.",
        true,
      );
      reportButton.disabled = false;
    }
  }
});

async function handleOpportunityAction(button, remove) {
  const opportunityId = Number(
    button.dataset[remove ? "unsaveOpportunity" : "saveOpportunity"],
  );
  button.disabled = true;
  try {
    await featureRequest(
      remove ? "/api/saved-opportunities/remove" : "/api/saved-opportunities",
      {
        method: "POST",
        body: JSON.stringify({ opportunity_id: opportunityId }),
      },
    );
    await Promise.all([loadSavedOpportunities(), loadRecommendations()]);
  } catch (error) {
    feedback(
      profileFeedback,
      error instanceof Error
        ? error.message
        : "Could not update saved opportunities.",
      true,
    );
    button.disabled = false;
  }
}

document.addEventListener("click", (event) => {
  const saveButton = event.target.closest("[data-save-opportunity]");
  const removeButton = event.target.closest("[data-unsave-opportunity]");
  if (saveButton) handleOpportunityAction(saveButton, false);
  else if (removeButton) handleOpportunityAction(removeButton, true);
});

messagePartner.addEventListener("change", async () => {
  try {
    await loadConversation();
  } catch (error) {
    feedback(
      messageFeedback,
      error instanceof Error ? error.message : "Could not load messages.",
      true,
    );
  }
});

document
  .querySelector("#refresh-messages")
  .addEventListener("click", async () => {
    try {
      await loadConversations();
    } catch (error) {
      feedback(
        messageFeedback,
        error instanceof Error ? error.message : "Could not refresh messages.",
        true,
      );
    }
  });

messageForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = messageForm.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    await featureRequest("/api/messages", {
      method: "POST",
      body: JSON.stringify({
        recipient_id: Number(messagePartner.value),
        message: messageForm.elements.namedItem("message").value,
      }),
    });
    messageForm.reset();
    feedback(messageFeedback, "Message sent.");
    await Promise.all([loadConversation(), loadNotifications()]);
  } catch (error) {
    feedback(
      messageFeedback,
      error instanceof Error ? error.message : "Could not send message.",
      true,
    );
  } finally {
    button.disabled = !messagePartner.value;
  }
});

verificationForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (
    await submitPlatformForm(
      verificationForm,
      "/api/verification",
      verificationFeedback,
      "Verification request submitted.",
    )
  ) {
    verificationForm.reset();
    await loadProfile();
  }
});

dealRoomForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (
    await submitPlatformForm(
      dealRoomForm,
      "/api/deal-rooms",
      dealRoomFeedback,
      "Deal room saved.",
    )
  ) {
    await loadDealRooms();
  }
});

dealRoomList.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-introduce-user]");
  if (!button) return;
  button.disabled = true;
  try {
    await featureRequest("/api/requests", {
      method: "POST",
      body: JSON.stringify({
        email: button.dataset.email,
        title: "Startup deal-room introduction",
        message: "I would like to connect and learn more about your startup.",
      }),
    });
    await loadNotifications();
    button.textContent = "Request sent";
  } catch (error) {
    feedback(
      dealRoomFeedback,
      error instanceof Error ? error.message : "Could not send request.",
      true,
    );
    button.disabled = false;
  }
});

moderationList.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-moderate]");
  if (!button) return;
  button.disabled = true;
  const payload = {
    kind: button.dataset.moderate,
    decision: button.dataset.decision,
  };
  payload[
    button.dataset.moderate === "verification" ? "request_id" : "report_id"
  ] = Number(button.dataset.id);
  try {
    await featureRequest("/api/admin/moderation", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    feedback(moderationFeedback, "Review saved.");
    await loadModeration();
  } catch (error) {
    feedback(
      moderationFeedback,
      error instanceof Error ? error.message : "Could not save review.",
      true,
    );
    button.disabled = false;
  }
});

async function safelyLoad(loader, feedbackElement) {
  try {
    await loader();
  } catch (error) {
    feedback(
      feedbackElement,
      error instanceof Error ? error.message : "Could not load this section.",
      true,
    );
  }
}

async function initializeFeatures() {
  try {
    const { user } = await featureRequest("/api/me");
    currentUser = user;
    dealRoomPanel.hidden = currentUser.role !== "startup founder";
    await Promise.all([
      safelyLoad(loadProfile, profileFeedback),
      safelyLoad(loadRecommendations, profileFeedback),
      safelyLoad(loadSavedOpportunities, profileFeedback),
      safelyLoad(loadNotifications, notificationFeedback),
      safelyLoad(loadDirectory, directoryFeedback),
      safelyLoad(loadConversations, messageFeedback),
      safelyLoad(loadDealRooms, dealRoomFeedback),
      safelyLoad(loadModeration, moderationFeedback),
    ]);
  } catch (error) {
    if (error instanceof Error && error.message === "Not logged in") {
      window.location.assign("login.html");
      return;
    }
    feedback(
      profileFeedback,
      error instanceof Error
        ? error.message
        : "Could not load platform features.",
      true,
    );
  }
}

initializeFeatures();
window.setInterval(() => {
  if (!document.hidden && currentUser)
    safelyLoad(loadNotifications, notificationFeedback);
}, 30000);

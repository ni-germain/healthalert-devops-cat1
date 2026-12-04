const trackForm = document.querySelector("#track-form");
const trackAlert = document.querySelector("#track-alert");
const trackingResult = document.querySelector("#tracking-result");
const trackingDetails = document.querySelector("#tracking-details");
const historyList = document.querySelector("#notification-history");
const cancelButton = document.querySelector("#cancel-request");
let csrfToken = "";
let trackedRequest = null;
let trackedPhone = "";

const textElement = (tag, className, value) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.textContent = value;
  return node;
};

function showTrackingError(message) {
  trackAlert.textContent = message;
  trackAlert.className = "form-alert error";
  trackAlert.hidden = false;
}

function showTrackSuccess(message) {
  trackAlert.textContent = message;
  trackAlert.className = "form-alert success";
  trackAlert.hidden = false;
}

function renderRequest(record) {
  trackedRequest = record;
  document.querySelector("#tracking-title").textContent = `${record.request_type} request · ${record.status}`;
  document.querySelector("#tracking-subtitle").textContent =
    `${record.reference_number} · submitted ${new Date(record.submitted_at).toLocaleString()}`;
  trackingDetails.replaceChildren();
  [
    ["Hospital", record.hospital_name],
    ["Status", record.status],
    ["Hospital response", record.response || "Awaiting hospital review."],
  ].forEach(([label, value]) => {
    const row = textElement("div", "detail-row");
    row.append(textElement("strong", "", label), textElement("span", "", value));
    trackingDetails.append(row);
  });
  if (record.service_details) {
    Object.entries(record.service_details).forEach(([key, value]) => {
      if (value === null || value === undefined) return;
      const row = textElement("div", "detail-row");
      row.append(
        textElement("strong", "", key.replaceAll("_", " ")),
        textElement("span", "", String(value)),
      );
      trackingDetails.append(row);
    });
  }
  historyList.replaceChildren();
  if (!record.notifications.length) {
    historyList.append(textElement("p", "", "No hospital updates have been recorded yet."));
  } else {
    record.notifications.forEach((item) => {
      const row = document.createElement("article");
      row.className = "audit-entry";
      row.append(
        textElement("strong", "", `${item.type.replaceAll("_", " ")} · ${item.hospital_name}`),
        textElement("span", "", `${new Date(item.created_at).toLocaleString()} · ${item.message}`),
        textElement("span", "", `In-app: ${item.channels.in_app}; email: ${item.channels.email}; SMS: ${item.channels.sms}`),
      );
      if (item.next_steps) row.append(textElement("p", "", item.next_steps));
      historyList.append(row);
    });
  }
  cancelButton.hidden = !["Pending", "Under Review", "Approved"].includes(record.status);
  trackingResult.hidden = false;
}

trackForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = Object.fromEntries(new FormData(trackForm).entries());
  const reference = values.reference_number.trim().toUpperCase();
  trackedPhone = values.phone;
  trackAlert.hidden = true;
  trackingResult.hidden = true;
  try {
    const response = await fetch(`/api/requests/${encodeURIComponent(reference)}`, {
      headers: { Accept: "application/json", "X-Request-Phone": trackedPhone },
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error?.message || `Request failed (${response.status})`);
    renderRequest(result.request);
  } catch (error) {
    showTrackingError(error.message);
  }
});

cancelButton.addEventListener("click", async () => {
  if (!trackedRequest || !window.confirm("Cancel this request? Any unoccupied bed or appointment reservation will be released.")) return;
  try {
    const response = await fetch(
      `/api/requests/${encodeURIComponent(trackedRequest.reference_number)}/cancel`,
      {
        method: "POST",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
          "X-Request-Phone": trackedPhone,
          "X-CSRF-Token": csrfToken,
        },
        body: "{}",
      },
    );
    const result = await response.json();
    if (!response.ok) throw new Error(result.error?.message || `Request failed (${response.status})`);
    showTrackSuccess(`Request cancelled. Email: ${result.notification_channels.email}; SMS: ${result.notification_channels.sms}.`);
    trackForm.requestSubmit();
  } catch (error) {
    showTrackingError(error.message);
  }
});

fetch("/api/security/csrf", { headers: { Accept: "application/json" } })
  .then((response) => response.json())
  .then((result) => { csrfToken = result.csrf_token; })
  .catch((error) => showTrackingError(`Could not prepare secure cancellation: ${error.message}`));

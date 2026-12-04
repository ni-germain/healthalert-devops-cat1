const alertBox = document.querySelector("#hospital-alert");
const requestList = document.querySelector("#request-list");
const requestTypeFilter = document.querySelector("#request-type-filter");
const requestStatusFilter = document.querySelector("#request-status-filter");
let csrfToken = "";
let account = null;
let hospitalId = "";
let hospitalName = "";
let hospitalRecords = [];

const el = (tag, className, value) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value !== undefined) node.textContent = value;
  return node;
};

function showMessage(message, type = "success") {
  alertBox.textContent = message;
  alertBox.className = `form-alert ${type}`;
  alertBox.hidden = false;
  alertBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

async function api(path, { method = "GET", body } = {}) {
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") headers["X-CSRF-Token"] = csrfToken;
  const response = await fetch(path, {
    method,
    headers,
    credentials: "same-origin",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const result = await response.json();
  if (response.status === 401) {
    window.location.assign("/admin");
    throw new Error("Your session has ended. Sign in again.");
  }
  if (!response.ok) throw new Error(result.error?.message || `Request failed (${response.status})`);
  return result;
}

function makeButton(label, callback, className = "button button-outline") {
  const button = el("button", className, label);
  button.type = "button";
  button.addEventListener("click", callback);
  return button;
}

function actionResult(action, errorPrefix) {
  return action().then(() => {
    showMessage("Update saved.");
    return loadAll();
  }).catch((error) => showMessage(`${errorPrefix}: ${error.message}`, "error"));
}

function requestDetails(record, card) {
  const lines = [
    ["Patient/contact", record.patient_name],
    ["Phone", record.phone],
    ["Email", record.email || "Not provided"],
  ];
  if (record.type === "beds") {
    lines.push(
      ["Bed category", record.bed_category],
      ["Preferred arrival", new Date(record.preferred_at).toLocaleString()],
      ["Additional information", record.additional_information || "None"],
    );
  } else if (record.type === "ambulances") {
    lines.push(
      ["Current location", record.current_location],
      ["Destination", record.hospital_name],
      ["Description", record.emergency_description],
      ["People requiring assistance", String(record.people_count)],
      ["Ambulance assignment", record.ambulance?.identifier
        ? `${record.ambulance.identifier} · ${record.ambulance.status}`
        : "Not assigned"],
    );
  } else {
    lines.push(
      ["Department/service", record.department],
      ["Preferred appointment", `${record.preferred_date} at ${record.preferred_time}`],
      ["Reason", record.reason],
    );
  }
  lines.forEach(([label, value]) => {
    const row = el("div", "staff-request-detail");
    row.append(el("strong", "", label), el("span", "", value));
    card.append(row);
  });
  if (record.response) card.append(el("p", "staff-response", `Previous response: ${record.response}`));
}

function addRequestActions(record, card) {
  const actions = el("div", "staff-request-actions");
  if (account.role === "super_admin" && record.unassigned) {
    const assignForm = el("form", "staff-action-form");
    const hospitalSelect = document.createElement("select");
    hospitalRecords.forEach((hospital) => {
      const option = el("option", "", hospital.name);
      option.value = hospital.hospital_id;
      hospitalSelect.append(option);
    });
    const assignButton = el("button", "button button-outline", "Assign hospital");
    assignButton.type = "submit";
    assignForm.append(hospitalSelect, assignButton);
    assignForm.addEventListener("submit", (event) => {
      event.preventDefault();
      actionResult(
        () => api(`/api/admin/requests/${record.request_id}/assign`, {
          method: "PUT", body: { hospital_id: hospitalSelect.value },
        }),
        "Could not assign hospital",
      );
    });
    actions.append(assignForm);
  }
  if (record.status === "Pending") {
    actions.append(makeButton("Mark under review", () => actionResult(
      () => api(`/api/admin/requests/${record.request_id}/status`, {
        method: "PUT", body: { status: "Under Review" },
      }),
      "Could not update request",
    )));
  }
  if (["Pending", "Under Review"].includes(record.status)) {
    const approval = el("form", "staff-action-form");
    if (record.type === "ambulances") {
      const vehicle = document.createElement("input");
      vehicle.name = "ambulance_identifier";
      vehicle.required = true;
      vehicle.maxLength = 80;
      vehicle.placeholder = "Actual hospital ambulance identifier";
      const stage = document.createElement("select");
      stage.name = "stage";
      ["Assigned", "Responding"].forEach((value) => {
        const option = el("option", "", value);
        option.value = value;
        stage.append(option);
      });
      approval.append(vehicle, stage);
    }
    const approveButton = el("button", "button button-primary", "Approve request");
    approveButton.type = "submit";
    approval.append(approveButton);
    approval.addEventListener("submit", (event) => {
      event.preventDefault();
      const body = record.type === "ambulances"
        ? Object.fromEntries(new FormData(approval).entries())
        : {};
      actionResult(
        () => api(`/api/admin/requests/${record.request_id}/approve`, { method: "PUT", body }),
        "Could not approve request",
      );
    });
    actions.append(approval);

    const rejection = el("form", "staff-action-form");
    const reason = document.createElement("textarea");
    reason.required = true;
    reason.maxLength = 1000;
    reason.placeholder = "Reason to share with the patient";
    const reject = el("button", "button button-outline", "Reject");
    reject.type = "submit";
    rejection.append(reason, reject);
    rejection.addEventListener("submit", (event) => {
      event.preventDefault();
      actionResult(
        () => api(`/api/admin/requests/${record.request_id}/reject`, {
          method: "PUT", body: { reason: reason.value },
        }),
        "Could not reject request",
      );
    });
    actions.append(rejection);

    const question = el("form", "staff-action-form");
    const message = document.createElement("textarea");
    message.required = true;
    message.maxLength = 1000;
    message.placeholder = "Ask the patient for additional information";
    const ask = el("button", "button button-outline", "Request information");
    ask.type = "submit";
    question.append(message, ask);
    question.addEventListener("submit", (event) => {
      event.preventDefault();
      actionResult(
        () => api(`/api/admin/requests/${record.request_id}/information`, {
          method: "PUT", body: { message: message.value },
        }),
        "Could not request information",
      );
    });
    actions.append(question);
  } else if (["Approved", "In Progress"].includes(record.status)) {
    if (record.status === "Approved") {
      actions.append(makeButton("Mark in progress", () => actionResult(
        () => api(`/api/admin/requests/${record.request_id}/status`, {
          method: "PUT", body: { status: "In Progress" },
        }),
        "Could not update progress",
      )));
    }
    if (record.type === "ambulances" && ["Assigned", "Responding"].includes(record.ambulance?.status)) {
      actions.append(makeButton("Mark ambulance returned / available", () => actionResult(
        () => api("/api/hospital/resources/ambulances", {
          method: "PUT", body: { action: "return", request_id: record.request_id },
        }),
        "Could not update ambulance status",
      )));
    }
    if (record.type === "appointments") {
      const reschedule = el("form", "staff-action-form");
      const date = document.createElement("input");
      date.type = "date";
      date.name = "preferred_date";
      date.required = true;
      const time = document.createElement("input");
      time.type = "time";
      time.name = "preferred_time";
      time.required = true;
      const move = el("button", "button button-outline", "Reschedule");
      move.type = "submit";
      reschedule.append(date, time, move);
      reschedule.addEventListener("submit", (event) => {
        event.preventDefault();
        actionResult(
          () => api(`/api/admin/requests/${record.request_id}/reschedule`, {
            method: "PUT",
            body: Object.fromEntries(new FormData(reschedule).entries()),
          }),
          "Could not reschedule appointment",
        );
      });
      actions.append(reschedule);
    }
    actions.append(makeButton("Mark completed", () => actionResult(
      () => api(`/api/admin/requests/${record.request_id}/status`, {
        method: "PUT", body: { status: "Completed" },
      }),
      "Could not complete request",
    )));
    if (record.type !== "ambulances" || !["Assigned", "Responding"].includes(record.ambulance?.status)) {
      actions.append(makeButton("Cancel and release", () => actionResult(
        () => api(`/api/admin/requests/${record.request_id}/status`, {
          method: "PUT", body: { status: "Cancelled" },
        }),
        "Could not cancel request",
      )));
    }
  }
  if (actions.childElementCount) card.append(actions);
}

function renderRequests(records) {
  requestList.replaceChildren();
  if (!records.length) {
    requestList.append(el("div", "empty-state", "No requests match the selected filters."));
    return;
  }
  records.forEach((record) => {
    const card = el("article", "staff-request-card");
    const heading = el("div", "staff-request-heading");
    heading.append(
      el("div", "", `${record.type} · ${record.status}`),
      el("span", "request-reference", record.reference_number),
    );
    card.append(heading);
    card.append(el("p", "staff-request-subtitle", `Received ${new Date(record.created_at).toLocaleString()}`));
    requestDetails(record, card);
    addRequestActions(record, card);
    requestList.append(card);
  });
}

async function loadRequests() {
  const params = new URLSearchParams();
  if (requestTypeFilter.value) params.set("type", requestTypeFilter.value);
  if (requestStatusFilter.value) params.set("status", requestStatusFilter.value);
  const result = await api(`/api/admin/requests?${params}`);
  renderRequests(result.items);
}

function fillResourceForm(form, record, fields) {
  form.reset();
  if (record.report_status !== "reported") return;
  fields.forEach((field) => {
    if (record[field] !== undefined && record[field] !== null) form.elements[field].value = record[field];
  });
}

function formatDepartments(departments = []) {
  return departments.map((row) =>
    `${row.name} | ${row.doctors_on_duty} | ${row.nurses_on_duty} | ${row.specialists_on_duty} | ${row.shift || ""}`
  ).join("\n");
}

function parseDepartments(value) {
  return value.split("\n").map((line) => line.trim()).filter(Boolean).map((line) => {
    const [name, doctors, nurses, specialists, shift] = line.split("|").map((part) => part.trim());
    return {
      name,
      doctors_on_duty: Number(doctors),
      nurses_on_duty: Number(nurses),
      specialists_on_duty: Number(specialists),
      shift: shift || "",
    };
  });
}

function renderResourceReportHistory(reports) {
  const list = document.querySelector("#hospital-resource-report-history");
  list.replaceChildren();
  if (!reports.length) {
    list.textContent = "No resource reports have been submitted for this hospital.";
    return;
  }
  reports.slice().reverse().forEach((report) => {
    const row = el("div", "audit-entry");
    const title = el(
      "strong",
      "",
      `${report.resource_type.replaceAll("_", " ")} · ${report.status}`,
    );
    const detail = el(
      "span",
      "",
      `Submitted ${new Date(report.submitted_at).toLocaleString()} by ${report.submitted_by}` +
        (report.rejection_reason ? ` · ${report.rejection_reason}` : ""),
    );
    row.append(title, detail);
    list.append(row);
  });
}

async function loadAll() {
  const resourcesPath = account.role === "super_admin"
    ? `/api/hospital/resources?hospital_id=${encodeURIComponent(hospitalId)}`
    : "/api/hospital/resources";
  const accountDataPromise = ["super_admin", "hospital_admin"].includes(account.role)
    ? api("/api/admin/accounts")
    : Promise.resolve({ items: [] });
  const [resourceData, notificationData, accountData] = await Promise.all([
    api(resourcesPath),
    api("/api/notifications"),
    accountDataPromise,
  ]);
  await loadRequests();
  hospitalName = resourceData.resources.hospital_name;
  document.querySelector("#hospital-name").textContent = hospitalName;
  document.querySelector("#hospital-account").textContent =
    `${account.display_name} · ${account.email} · ${account.role.replaceAll("_", " ")}`;
  fillResourceForm(document.querySelector("#hospital-beds-form"), resourceData.resources.bed_report, [
    "total_beds", "occupied_beds", "icu_total", "icu_occupied", "emergency_total", "emergency_occupied",
  ]);
  fillResourceForm(document.querySelector("#hospital-ambulance-form"), resourceData.resources.ambulance_report, [
    "total_ambulances", "available", "assigned", "responding", "maintenance",
  ]);
  fillResourceForm(document.querySelector("#hospital-staff-form"), resourceData.resources.staff_report, [
    "doctors_on_duty", "nurses_on_duty", "specialists_on_duty",
  ]);
  document.querySelector("#hospital-staff-form").elements.departments.value =
    formatDepartments(resourceData.resources.staff_report.departments || []);
  renderResourceReportHistory(resourceData.resources.resource_reports || []);
  const notifications = document.querySelector("#hospital-notifications");
  notifications.replaceChildren();
  if (!notificationData.items.length) {
    notifications.append(el("p", "", "No hospital notifications yet."));
  } else {
    notificationData.items.forEach((item) => {
      const row = el("div", "audit-entry");
      row.append(
        el("strong", "", `${item.type.replaceAll("_", " ")} · ${item.service}`),
        el("span", "", `${item.reference_number} · ${new Date(item.created_at).toLocaleString()} · ${item.message}`),
      );
      if (!item.read_by_staff) {
        row.append(makeButton("Mark read", () => actionResult(
          () => api(`/api/notifications/${item.notification_id}/read`, { method: "PUT", body: {} }),
          "Could not mark notification read",
        )));
      }
      notifications.append(row);
    });
  }
  const accountList = document.querySelector("#hospital-account-list");
  accountList.replaceChildren();
  accountData.items.forEach((staffAccount) => {
    const row = el("div", "audit-entry");
    row.append(el(
      "span",
      "",
      `${staffAccount.display_name} · ${staffAccount.email} · ${staffAccount.role}`,
    ));
    row.append(makeButton("Issue reset token", async () => {
      try {
        const result = await api(
          `/api/admin/accounts/${encodeURIComponent(staffAccount.account_id)}/reset-password`,
          { method: "POST", body: {} },
        );
        showMessage(`Reset token expires in 30 minutes. Share it through an approved secure channel: ${result.reset_token}`);
      } catch (error) {
        showMessage(error.message, "error");
      }
    }));
    accountList.append(row);
  });
}

document.querySelector("#refresh-requests").addEventListener("click", () =>
  loadRequests().catch((error) => showMessage(error.message, "error"))
);
requestTypeFilter.addEventListener("change", () =>
  loadRequests().catch((error) => showMessage(error.message, "error"))
);
requestStatusFilter.addEventListener("change", () =>
  loadRequests().catch((error) => showMessage(error.message, "error"))
);

document.querySelector("#password-change-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = Object.fromEntries(new FormData(event.currentTarget).entries());
  try {
    await api("/api/auth/password", { method: "PUT", body: values });
    event.currentTarget.reset();
    if (account) account.must_change_password = false;
    showMessage("Password changed successfully.");
    await loadAll();
  } catch (error) {
    showMessage(error.message, "error");
  }
});

document.querySelector("#hospital-logout").addEventListener("click", async () => {
  try {
    await api("/api/auth/logout", { method: "POST", body: {} });
    window.location.assign("/admin");
  } catch (error) {
    showMessage(error.message, "error");
  }
});

document.querySelector("#hospital-beds-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = Object.fromEntries(new FormData(event.currentTarget).entries());
  ["total_beds", "occupied_beds", "icu_total", "icu_occupied", "emergency_total", "emergency_occupied"]
    .forEach((field) => { values[field] = Number(values[field]); });
  if (account.role === "super_admin") values.hospital_id = hospitalId;
  try {
    await api("/api/hospital/resources/beds", { method: "PUT", body: values });
    showMessage("Bed report submitted for Super Administrator review; public availability was not changed.");
    await loadAll();
  } catch (error) {
    showMessage(error.message, "error");
  }
});

document.querySelector("#hospital-ambulance-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = Object.fromEntries(new FormData(event.currentTarget).entries());
  ["total_ambulances", "available", "assigned", "responding", "maintenance"]
    .forEach((field) => { values[field] = Number(values[field]); });
  if (account.role === "super_admin") values.hospital_id = hospitalId;
  try {
    await api("/api/hospital/resources/ambulances", { method: "PUT", body: values });
    showMessage("Ambulance report submitted for Super Administrator review; public availability was not changed.");
    await loadAll();
  } catch (error) {
    showMessage(error.message, "error");
  }
});

document.querySelector("#hospital-staff-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = Object.fromEntries(new FormData(event.currentTarget).entries());
  ["doctors_on_duty", "nurses_on_duty", "specialists_on_duty"]
    .forEach((field) => { values[field] = Number(values[field]); });
  values.departments = parseDepartments(values.departments);
  if (account.role === "super_admin") values.hospital_id = hospitalId;
  try {
    await api("/api/hospital/resources/medical-staff", { method: "PUT", body: values });
    showMessage("Staffing report submitted for Super Administrator review; public figures were not changed.");
    await loadAll();
  } catch (error) {
    showMessage(error.message, "error");
  }
});

document.querySelector("#appointment-capacity-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = Object.fromEntries(new FormData(event.currentTarget).entries());
  values.capacity = Number(values.capacity);
  if (account.role === "super_admin") values.hospital_id = hospitalId;
  try {
    await api("/api/hospital/resources/appointments", { method: "PUT", body: values });
    event.currentTarget.reset();
    showMessage("Appointment slot capacity saved.");
  } catch (error) {
    showMessage(error.message, "error");
  }
});

document.querySelector("#hospital-account-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = Object.fromEntries(new FormData(event.currentTarget).entries());
  if (account.role === "hospital_admin") {
    values.role = "hospital_staff";
  } else {
    values.hospital_id = document.querySelector("#account-hospital-select").value;
  }
  try {
    const result = await api("/api/admin/accounts", { method: "POST", body: values });
    showMessage(
      result.temporary_password
        ? `Staff account created. Share this temporary password through a secure channel; it will be shown only once: ${result.temporary_password}`
        : "Staff account created.",
    );
    event.currentTarget.reset();
  } catch (error) {
    showMessage(error.message, "error");
  }
});

async function start() {
  try {
    const session = await api("/api/admin/session");
    if (!session.authenticated) {
      window.location.assign("/admin");
      return;
    }
    account = session.account;
    csrfToken = session.csrf_token || "";
    if (!["hospital_admin", "hospital_staff"].includes(account.role)) {
      if (account.role !== "super_admin") {
        window.location.assign("/admin");
        return;
      }
    }
    if (account.role === "super_admin") {
      const directory = await api("/api/hospitals");
      hospitalRecords = directory.items;
      const selector = document.querySelector("#hospital-selector");
      const accountSelector = document.querySelector("#account-hospital-select");
      hospitalRecords.forEach((hospital) => {
        [selector, accountSelector].forEach((select) => {
          const option = el("option", "", hospital.name);
          option.value = hospital.hospital_id;
          select.append(option);
        });
      });
      hospitalId = hospitalRecords[0]?.hospital_id || "";
      document.querySelector("#hospital-selector-wrapper").hidden = false;
      document.querySelector("#account-role-wrapper").hidden = false;
      document.querySelector("#account-hospital-wrapper").hidden = false;
      document.querySelector("#hospital-selector").addEventListener("change", (event) => {
        hospitalId = event.currentTarget.value;
        loadAll().catch((error) => showMessage(error.message, "error"));
      });
    } else {
      hospitalId = account.hospital_id;
    }
    document.querySelector("#hospital-account-editor").hidden =
      !["hospital_admin", "super_admin"].includes(account.role);
    document.querySelector("#hospital-accounts-nav").hidden =
      !["hospital_admin", "super_admin"].includes(account.role);
    const requestedType = new URLSearchParams(window.location.search).get("type");
    if (["appointments", "beds", "ambulances"].includes(requestedType)) {
      requestTypeFilter.value = requestedType;
    }
    if (account.must_change_password) {
      showMessage("Your temporary password must be changed before accessing hospital information.", "error");
      return;
    }
    await loadAll();
  } catch (error) {
    showMessage(error.message, "error");
  }
}

start();

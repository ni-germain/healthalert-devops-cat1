const adminAlert = document.querySelector("#admin-alert");
const loginPanel = document.querySelector("#login-panel");
const dashboardPanel = document.querySelector("#dashboard-panel");
let csrfToken = "";
let hospitalRecords = [];
let accountRecords = [];
let bedRecords = [];
let staffRecords = [];
let ambulanceRecords = [];
let firstAidRecords = [];

async function adminRequest(path, { method = "GET", body, authenticated = false } = {}) {
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (authenticated && method !== "GET") headers["X-CSRF-Token"] = csrfToken;
  const response = await fetch(path, {
    method,
    headers,
    credentials: "same-origin",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const result = response.status === 204 ? {} : await response.json();
  if (!response.ok) throw new Error(result.error?.message || `Request failed (${response.status})`);
  return result;
}

function showAdminMessage(message, type = "success") {
  adminAlert.textContent = message;
  adminAlert.className = `form-alert ${type}`;
  adminAlert.hidden = false;
  adminAlert.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function formValues(form) {
  return Object.fromEntries(new FormData(form).entries());
}

function setSelect(select, records, idKey, labelKey) {
  select.replaceChildren();
  records.forEach((record) => {
    const option = document.createElement("option");
    option.value = record[idKey];
    option.textContent = record[labelKey];
    select.append(option);
  });
}

function fillHospitalEditor() {
  const form = document.querySelector("#hospital-edit-form");
  const record = hospitalRecords.find((row) => row.hospital_id === form.elements.hospital_id.value);
  if (!record) return;
  form.elements.name.value = record.name;
  form.elements.district.value = record.district;
  form.elements.facility_type.value = record.facility_type;
  form.elements.sector.value = record.sector;
  form.elements.cell.value = record.cell;
  form.elements.website.value = record.website || "";
  form.elements.source_url.value = record.source_url;
  form.elements.services.value = (record.services || []).join("\n");
  form.elements.services_source_url.value = record.services_source_url || "";
  form.elements.operating_status.value = record.operating_status || "";
  form.elements.operating_status_source_url.value = record.operating_status_source_url || "";
  form.elements.contact_phone.value = record.contact_phone || "";
  form.elements.contact_label.value = record.contact_label || "";
  form.elements.contact_source_url.value = record.contact_source_url || "";
  form.elements.source_checked.checked = false;
}

function fillResourceForm(formId, records, fields) {
  const form = document.querySelector(formId);
  const hospitalId = form.elements.hospital_id.value;
  const record = records.find((row) => row.hospital_id === hospitalId && row.report_status === "reported");
  form.reset();
  form.elements.hospital_id.value = hospitalId;
  if (!record) return;
  fields.forEach((field) => {
    if (field === "departments") {
      form.elements[field].value = record[field].map((row) =>
        `${row.name} | ${row.doctors_on_duty} | ${row.nurses_on_duty} | ${row.specialists_on_duty}`
      ).join("\n");
    } else {
      form.elements[field].value = record[field];
    }
  });
}

function fillBedsForm() {
  fillResourceForm("#beds-form", bedRecords, [
    "total_beds", "occupied_beds", "icu_total", "icu_occupied", "emergency_total", "emergency_occupied",
  ]);
}

function fillStaffForm() {
  fillResourceForm("#staff-form", staffRecords, [
    "doctors_on_duty", "nurses_on_duty", "specialists_on_duty", "departments",
  ]);
}

function fillAmbulanceForm() {
  fillResourceForm("#ambulance-form", ambulanceRecords, [
    "total_ambulances", "available", "assigned", "responding", "maintenance",
  ]);
}

function fillFirstAidEditor() {
  const form = document.querySelector("#first-aid-form");
  const article = firstAidRecords.find((row) => row.id === form.elements.article_id.value);
  if (!article) return;
  form.elements.title.value = article.title;
  form.elements.summary.value = article.summary;
  form.elements.steps.value = article.steps.join("\n");
}

function hospitalPayload(form) {
  const values = formValues(form);
  return {
    name: values.name,
    district: values.district,
    facility_type: values.facility_type,
    sector: values.sector,
    cell: values.cell,
    website: values.website || null,
    source_url: values.source_url,
    services: values.services.split("\n").map((item) => item.trim()).filter(Boolean),
    services_source_url: values.services_source_url || null,
    operating_status: values.operating_status || null,
    operating_status_source_url: values.operating_status_source_url || null,
    source_checked: form.elements.source_checked.checked,
    contact_phone: values.contact_phone || null,
    contact_label: values.contact_label || null,
    contact_source_url: values.contact_source_url || null,
  };
}

function setMetric(id, value) {
  const metric = document.querySelector(id);
  if (metric) metric.textContent = value.toLocaleString();
}

function renderAdminMetrics(summary, beds, staff, ambulances, requests) {
  setMetric("#metric-hospitals", summary.hospitals);
  setMetric("#metric-facilities", summary.facilities);
  setMetric(
    "#metric-beds",
    beds.filter((row) => row.report_status === "reported")
      .reduce((total, row) => total + row.total_beds, 0),
  );
  setMetric(
    "#metric-available-beds",
    beds.filter((row) => row.report_status === "reported")
      .reduce((total, row) => total + row.available_beds, 0),
  );
  setMetric(
    "#metric-staff",
    staff.filter((row) => row.report_status === "reported")
      .reduce(
        (total, row) => total + row.doctors_on_duty + row.nurses_on_duty + row.specialists_on_duty,
        0,
      ),
  );
  setMetric(
    "#metric-ambulances",
    ambulances.filter((row) => row.report_status === "reported")
      .reduce((total, row) => total + row.available, 0),
  );
  setMetric("#metric-pending", requests.filter((row) => row.status === "Pending").length);
  setMetric("#metric-approved", requests.filter((row) => row.status === "Approved").length);
}

async function loadAdminData() {
  const [hospitals, reports, contacts, firstAid, audit, accounts, summary, beds, staff, ambulances, requests] = await Promise.all([
    adminRequest("/api/hospitals"),
    adminRequest("/api/admin/resource-reports"),
    adminRequest("/api/emergency-contacts"),
    adminRequest("/api/first-aid"),
    adminRequest("/api/admin/audit"),
    adminRequest("/api/admin/accounts"),
    adminRequest("/api/summary"),
    adminRequest("/api/beds"),
    adminRequest("/api/medical-staff"),
    adminRequest("/api/ambulances"),
    adminRequest("/api/admin/requests"),
  ]);
  renderAdminMetrics(summary, beds.items, staff.items, ambulances.items, requests.items);
  hospitalRecords = hospitals.items;
  bedRecords = reports.items.map((row) => row.beds);
  staffRecords = reports.items.map((row) => row.medical_staff);
  ambulanceRecords = reports.items.map((row) => row.ambulances);
  firstAidRecords = firstAid.items;
  accountRecords = accounts.items;
  document.querySelectorAll(".hospital-select").forEach((select) =>
    setSelect(select, hospitalRecords, "hospital_id", "name")
  );
  setSelect(document.querySelector("#edit-hospital-select"), hospitalRecords, "hospital_id", "name");
  setSelect(document.querySelector("#account-hospital-select"), hospitalRecords, "hospital_id", "name");
  setSelect(document.querySelector("#first-aid-select"), firstAidRecords, "id", "category");
  fillHospitalEditor();
  fillBedsForm();
  fillStaffForm();
  fillAmbulanceForm();
  fillFirstAidEditor();
  renderAccounts();
  const auditList = document.querySelector("#audit-list");
  auditList.replaceChildren();
  if (!audit.items.length) {
    auditList.textContent = "No administrative changes have been recorded yet.";
  } else {
    audit.items.forEach((entry) => {
      const row = document.createElement("div");
      row.className = "audit-entry";
      const action = document.createElement("strong");
      action.textContent = `${entry.action} ${entry.resource}`;
      const detail = document.createElement("span");
      detail.textContent = `${entry.resource_id} · ${entry.actor} · ${new Date(entry.timestamp).toLocaleString()}`;
      row.append(action, detail);
      auditList.append(row);
    });
  }
}

function renderAccounts() {
  const list = document.querySelector("#platform-account-list");
  list.replaceChildren();
  if (!accountRecords.length) {
    list.textContent = "No hospital accounts have been created.";
    return;
  }
  accountRecords.forEach((account) => {
    const row = document.createElement("div");
    row.className = "audit-entry";
    const detail = document.createElement("span");
    detail.textContent = `${account.display_name} · ${account.email} · ${account.role} · ${account.hospital_id}`;
    const reset = document.createElement("button");
    reset.className = "button button-outline";
    reset.type = "button";
    reset.textContent = "Issue reset token";
    reset.addEventListener("click", async () => {
      try {
        const result = await adminRequest(
          `/api/admin/accounts/${encodeURIComponent(account.account_id)}/reset-password`,
          { method: "POST", authenticated: true, body: {} },
        );
        showAdminMessage(
          `Reset token expires in 30 minutes. Share it through an approved secure channel: ${result.reset_token}`,
        );
      } catch (error) {
        showAdminMessage(error.message, "error");
      }
    });
    row.append(detail, reset);
    list.append(row);
  });
}

function showDashboard(username) {
  loginPanel.hidden = true;
  dashboardPanel.hidden = false;
  document.querySelector("#signed-in-user").textContent = `Authenticated as ${username}`;
}

const adminEmail = document.querySelector("#login-form [name=email]");
adminEmail.addEventListener("input", () => {
  const atIndex = adminEmail.value.lastIndexOf("@");
  const domain = adminEmail.value.slice(atIndex + 1);
  if (atIndex > 0 && domain.endsWith(".") && !domain.endsWith("..")) {
    adminEmail.value = adminEmail.value.slice(0, -1);
  }
});

document.querySelector("#login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  try {
    const result = await adminRequest("/api/auth/login", { method: "POST", body: formValues(form) });
    csrfToken = result.csrf_token;
    if (result.account.role !== "super_admin") {
      window.location.assign("/hospital");
      return;
    }
    showDashboard(result.account.email);
    await loadAdminData();
    showAdminMessage("Signed in. Source-verified changes will be audited.");
    form.reset();
  } catch (error) {
    showAdminMessage(error.message, "error");
  }
});

async function logoutAdmin() {
  try {
    await adminRequest("/api/auth/logout", { method: "POST", authenticated: true, body: {} });
    csrfToken = "";
    dashboardPanel.hidden = true;
    loginPanel.hidden = false;
    showAdminMessage("You have signed out.");
  } catch (error) {
    showAdminMessage(error.message, "error");
  }
}

document.querySelector("#logout-button").addEventListener("click", logoutAdmin);
document.querySelector("#admin-sidebar-logout").addEventListener("click", logoutAdmin);

document.querySelector("#hospital-edit-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const id = form.elements.hospital_id.value;
  try {
    await adminRequest(`/api/admin/hospitals/${encodeURIComponent(id)}`, {
      method: "PUT", authenticated: true, body: hospitalPayload(form),
    });
    showAdminMessage("Source-verified facility details saved.");
    await loadAdminData();
  } catch (error) {
    showAdminMessage(error.message, "error");
  }
});

document.querySelector("#hospital-add-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  try {
    await adminRequest("/api/admin/hospitals", {
      method: "POST", authenticated: true, body: hospitalPayload(form),
    });
    showAdminMessage("Source-verified facility added.");
    form.reset();
    await loadAdminData();
  } catch (error) {
    showAdminMessage(error.message, "error");
  }
});

document.querySelector("#beds-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const values = formValues(form);
  const id = encodeURIComponent(values.hospital_id);
  const body = {};
  ["total_beds", "occupied_beds", "icu_total", "icu_occupied", "emergency_total", "emergency_occupied"]
    .forEach((field) => { body[field] = Number(values[field]); });
  try {
    await adminRequest(`/api/admin/beds/${id}`, { method: "PUT", authenticated: true, body });
    showAdminMessage("Bed availability report saved with your account and timestamp.");
    await loadAdminData();
  } catch (error) {
    showAdminMessage(error.message, "error");
  }
});

document.querySelector("#staff-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const values = formValues(form);
  const id = encodeURIComponent(values.hospital_id);
  const departments = values.departments.split("\n").map((line) => line.trim()).filter(Boolean).map((line) => {
    const [name, doctors, nurses, specialists] = line.split("|").map((part) => part.trim());
    return {
      name,
      doctors_on_duty: Number(doctors),
      nurses_on_duty: Number(nurses),
      specialists_on_duty: Number(specialists),
    };
  });
  const body = {
    doctors_on_duty: Number(values.doctors_on_duty),
    nurses_on_duty: Number(values.nurses_on_duty),
    specialists_on_duty: Number(values.specialists_on_duty),
    departments,
  };
  try {
    await adminRequest(`/api/admin/medical-staff/${id}`, { method: "PUT", authenticated: true, body });
    showAdminMessage("Staffing report saved with your account and timestamp.");
    await loadAdminData();
  } catch (error) {
    showAdminMessage(error.message, "error");
  }
});

document.querySelector("#ambulance-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = formValues(event.currentTarget);
  const id = encodeURIComponent(values.hospital_id);
  const body = {
    total_ambulances: Number(values.total_ambulances),
    available: Number(values.available),
    assigned: Number(values.assigned),
    responding: Number(values.responding),
    maintenance: Number(values.maintenance),
  };
  try {
    await adminRequest(`/api/admin/ambulances/${id}`, { method: "PUT", authenticated: true, body });
    showAdminMessage("Ambulance status report saved with your account and timestamp.");
    await loadAdminData();
  } catch (error) {
    showAdminMessage(error.message, "error");
  }
});

document.querySelector("#platform-account-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const values = formValues(form);
  if (!values.password) delete values.password;
  try {
    const result = await adminRequest("/api/admin/accounts", {
      method: "POST",
      authenticated: true,
      body: values,
    });
    showAdminMessage(
      result.temporary_password
        ? `Account created. Share this temporary password through an approved secure channel; it is shown once: ${result.temporary_password}`
        : "Hospital account created.",
    );
    form.reset();
    await loadAdminData();
  } catch (error) {
    showAdminMessage(error.message, "error");
  }
});

document.querySelector("#password-change-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  try {
    await adminRequest("/api/auth/password", {
      method: "PUT",
      authenticated: true,
      body: formValues(form),
    });
    form.reset();
    showAdminMessage("Password changed successfully.");
  } catch (error) {
    showAdminMessage(error.message, "error");
  }
});

document.querySelector("#contact-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const values = formValues(form);
  values.source_checked = form.elements.source_checked.checked;
  try {
    await adminRequest("/api/admin/emergency-contacts", { method: "POST", authenticated: true, body: values });
    showAdminMessage("Official contact added with the source-check attestation.");
    form.reset();
    await loadAdminData();
  } catch (error) {
    showAdminMessage(error.message, "error");
  }
});

document.querySelector("#first-aid-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = formValues(event.currentTarget);
  try {
    await adminRequest(`/api/admin/first-aid/${encodeURIComponent(values.article_id)}`, {
      method: "PUT",
      authenticated: true,
      body: { title: values.title, summary: values.summary, steps: values.steps.split("\n").map((step) => step.trim()).filter(Boolean) },
    });
    showAdminMessage("First-aid article review saved; source attribution is unchanged.");
    await loadAdminData();
  } catch (error) {
    showAdminMessage(error.message, "error");
  }
});

document.querySelector("#edit-hospital-select").addEventListener("change", fillHospitalEditor);
document.querySelector("#beds-form").elements.hospital_id.addEventListener("change", fillBedsForm);
document.querySelector("#staff-form").elements.hospital_id.addEventListener("change", fillStaffForm);
document.querySelector("#ambulance-form").elements.hospital_id.addEventListener("change", fillAmbulanceForm);
document.querySelector("#first-aid-select").addEventListener("change", fillFirstAidEditor);

adminRequest("/api/admin/session").then(async (state) => {
  if (!state.authenticated) return;
  csrfToken = state.csrf_token || "";
  if (state.account.role !== "super_admin") {
    window.location.assign("/hospital");
    return;
  }
  showDashboard(state.account.email);
  try {
    await loadAdminData();
  } catch (error) {
    showAdminMessage(error.message, "error");
  }
}).catch((error) => showAdminMessage(error.message, "error"));

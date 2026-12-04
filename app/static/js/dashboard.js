const api = async (path) => {
  const response = await fetch(path, { headers: { Accept: "application/json" } });
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return response.json();
};

const element = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

const summaryGrid = document.querySelector("#summary-grid");
const hospitalList = document.querySelector("#hospital-list");
const bedsList = document.querySelector("#beds-list");
const staffList = document.querySelector("#staff-list");
const ambulanceList = document.querySelector("#ambulance-list");
const emergencyContacts = document.querySelector("#emergency-contacts");
const firstAidList = document.querySelector("#first-aid-list");
const hospitalSearch = document.querySelector("#hospital-search");
const districtFilter = document.querySelector("#district-filter");
const toast = document.querySelector("#toast");
let hospitals = [];
let bedReports = [];
let staffReports = [];
let ambulanceReports = [];
let patientCsrfToken = "";
let toastTimer;

function showToast(message) {
  if (!toast) return;
  toast.textContent = message;
  toast.classList.add("toast-visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("toast-visible"), 3200);
}

function renderSummary(data) {
  if (!summaryGrid) return;
  summaryGrid.replaceChildren();
  const districtCounts = data.district_counts || {};
  const cards = [
    ["Facilities listed", data.facilities ?? data.hospitals, "Hospitals and other providers"],
    ["Gasabo", districtCounts.Gasabo || 0, "Source-linked facilities"],
    ["Kicukiro", districtCounts.Kicukiro || 0, "Source-linked facilities"],
    ["Nyarugenge", districtCounts.Nyarugenge || 0, "Source-linked facilities"],
    ["Facility types", data.facility_types, "Distinct categories listed"],
    ["Source checked", data.source_checked_at?.slice(0, 10) || "Not reported", "Latest directory check"],
  ];
  cards.forEach(([label, value, note], index) => {
    const card = element("article", "summary-card");
    card.append(element("span", "summary-index", `0${index + 1}`));
    card.append(element(
      "span",
      "summary-value",
      typeof value === "number" ? value.toLocaleString() : value,
    ));
    card.append(element("strong", "summary-label", label));
    card.append(element("small", "summary-note", note));
    summaryGrid.append(card);
  });
}

function renderHospitals(records) {
  if (!hospitalList) return;
  hospitalList.replaceChildren();
  document.querySelector("#hospital-count").textContent = `${records.length} ${records.length === 1 ? "facility" : "facilities"}`;
  if (!records.length) {
    hospitalList.append(element("div", "empty-state", "No facilities match those filters."));
    return;
  }
  records.forEach((hospital) => {
    const card = element("article", "hospital-card");
    const top = element("div", "hospital-card-top");
    top.append(element("span", "district-pill", hospital.district));
    top.append(element("span", "district-pill", hospital.facility_type));
    card.append(top);
    card.append(element("h3", "", hospital.name));
    const locationParts = [
      hospital.sector && `${hospital.sector} sector`,
      hospital.cell && `${hospital.cell} cell`,
      hospital.physical_address,
    ].filter(Boolean);
    card.append(element(
      "p",
      "hospital-location",
      locationParts.length ? locationParts.join(" · ") : "Administrative address not reported",
    ));
    const services = hospital.services || [];
    card.append(element(
      "p",
      "hospital-services",
      services.length ? `Reported services: ${services.join(", ")}` : "Services not reported by linked source",
    ));
    if (hospital.contact_phone) {
      const phone = element("a", "text-link", `${hospital.contact_label || "Public contact"}: ${hospital.contact_phone}`);
      phone.href = `tel:${hospital.contact_phone.replace(/[^\d+]/g, "")}`;
      card.append(phone);
    }
    if (hospital.verification_status === "institutional_provider_directory") {
      card.append(element(
        "p",
        "verification-note",
        "MMI provider listing; registration and current operation not independently confirmed.",
      ));
    }
    const footer = element("div", "hospital-card-footer");
    footer.append(element("span", "freshness", `Source checked ${hospital.source_checked_at.slice(0, 10)}`));
    const details = element("a", "text-button", "View details →");
    details.href = `/hospitals/${encodeURIComponent(hospital.hospital_id)}`;
    footer.append(details);
    card.append(footer);
    if (hospital.source_url) {
      const source = element("a", "text-link", "Record source ↗");
      source.href = hospital.source_url;
      source.target = "_blank";
      source.rel = "noopener noreferrer";
      card.append(source);
    }
    if (hospital.website) {
      const website = element("a", "text-link", "Official website ↗");
      website.href = hospital.website;
      website.target = "_blank";
      website.rel = "noopener noreferrer";
      card.append(website);
    }
    hospitalList.append(card);
  });
}

function filterHospitals() {
  if (!hospitalList || !hospitalSearch || !districtFilter) return;
  const query = hospitalSearch.value.trim().toLocaleLowerCase();
  const district = districtFilter.value;
  const facilityType = document.querySelector("#facility-type-filter").value;
  const service = document.querySelector("#service-filter").value;
  renderHospitals(hospitals.filter((hospital) =>
    (!district || hospital.district === district) &&
    (!facilityType || hospital.facility_type === facilityType) &&
    (!service || (hospital.services || []).some((item) => item === service)) &&
    (!query || `${hospital.name} ${hospital.facility_type} ${hospital.district} ${hospital.sector} ${hospital.cell} ${(hospital.services || []).join(" ")}`.toLocaleLowerCase().includes(query))
  ));
}

function reportMeta(record) {
  if (record.report_status !== "reported") return;
  const updated = new Date(record.last_updated).toLocaleString();
  return element("small", "resource-update-meta", `Updated ${updated} by ${record.updated_by}`);
}

function renderBeds(items) {
  if (!bedsList) return;
  bedsList.replaceChildren();
  if (!items.length) {
    bedsList.append(element("p", "empty-state", "No bed reports match these filters."));
    return;
  }
  items.forEach((record) => {
    const row = element("article", "resource-row");
    row.append(element("div", "resource-row-heading", record.hospital_name));
    if (record.report_status !== "reported") {
      row.append(element("span", "resource-state", "Not reported · awaiting hospital update"));
    } else {
      row.append(element("p", "", `${record.total_beds} total · ${record.occupied_beds} occupied · ${record.reserved_beds} reserved · ${record.available_beds} available`));
      row.append(element("p", "", `General: ${record.general_available} available · ICU: ${record.icu_available} available · Emergency: ${record.emergency_available} available`));
      row.append(element("p", "", `ICU: ${record.icu_occupied}/${record.icu_total} occupied (${record.icu_available} available) · Emergency: ${record.emergency_occupied}/${record.emergency_total} occupied (${record.emergency_available} available)`));
      row.append(reportMeta(record));
    }
    bedsList.append(row);
  });
}

function renderStaff(items) {
  if (!staffList) return;
  staffList.replaceChildren();
  if (!items.length) {
    staffList.append(element("p", "empty-state", "No staffing reports match these filters."));
    return;
  }
  items.forEach((record) => {
    const row = element("article", "resource-row");
    row.append(element("div", "resource-row-heading", record.hospital_name));
    if (record.report_status !== "reported") {
      row.append(element("span", "resource-state", "Not reported · awaiting hospital update"));
    } else {
      row.append(element("p", "", `${record.doctors_on_duty} doctors · ${record.nurses_on_duty} nurses · ${record.specialists_on_duty} specialists on duty`));
      if (record.departments.length) {
        row.append(element("p", "", record.departments.map((department) =>
          `${department.name}: ${department.doctors_on_duty} doctors, ${department.nurses_on_duty} nurses, ${department.specialists_on_duty} specialists`
        ).join(" · ")));
      }
      row.append(reportMeta(record));
    }
    staffList.append(row);
  });
}

function renderAmbulances(items) {
  if (!ambulanceList) return;
  ambulanceList.replaceChildren();
  if (!items.length) {
    ambulanceList.append(element("p", "empty-state", "No ambulance reports match these filters."));
    return;
  }
  items.forEach((record) => {
    const row = element("article", "resource-row");
    row.append(element("div", "resource-row-heading", record.hospital_name));
    if (record.report_status !== "reported") {
      row.append(element("span", "resource-state", "Not reported · awaiting hospital update"));
    } else {
      row.append(element("p", "", `${record.total_ambulances} total · ${record.available} available · ${record.assigned} assigned · ${record.responding} responding · ${record.maintenance} under maintenance`));
      row.append(reportMeta(record));
    }
    ambulanceList.append(row);
  });
}

function renderContacts(items) {
  if (!emergencyContacts) return;
  emergencyContacts.replaceChildren();
  items.forEach((contact) => {
    const card = element("div", "emergency-contact-card");
    const link = element("a", "emergency-contact");
    const digits = contact.number.replace(/[^\d+]/g, "");
    link.href = `tel:${digits}`;
    link.append(element("span", "contact-category", contact.category));
    link.append(element("strong", "", contact.number));
    link.append(element("small", "", contact.name));
    card.append(link);
    const source = element("a", "contact-source", "Official source ↗");
    source.href = contact.source_url;
    source.target = "_blank";
    source.rel = "noopener noreferrer";
    card.append(source);
    emergencyContacts.append(card);
  });
}

function renderFirstAid(items) {
  if (!firstAidList) return;
  firstAidList.replaceChildren();
  items.forEach((article) => {
    const details = element("details", "first-aid-card");
    const summary = element("summary");
    summary.append(element("span", "first-aid-category", article.category), element("strong", "", article.title));
    details.append(summary);
    details.append(element("p", "first-aid-summary", article.summary));
    const list = element("ol", "first-aid-steps");
    article.steps.forEach((step) => list.append(element("li", "", step)));
    details.append(list);
    const source = element("a", "first-aid-source", `Guidance source: ${article.source_name} ↗`);
    source.href = article.source_url;
    source.target = "_blank";
    source.rel = "noopener noreferrer";
    details.append(source);
    firstAidList.append(details);
  });
}

async function loadDashboard() {
  try {
    const [csrf, summary, hospitalData, beds, staff, ambulances, contacts, firstAid] = await Promise.all([
      api("/api/security/csrf"),
      api("/api/summary"),
      api("/api/hospitals"),
      api("/api/beds"),
      api("/api/medical-staff"),
      api("/api/ambulances"),
      api("/api/emergency-contacts"),
      api("/api/first-aid"),
    ]);
    patientCsrfToken = csrf.csrf_token;
    hospitals = hospitalData.items;
    populateDirectoryFilters();
    populateRequestHospitalSelects();
    populateResourceFilters();
    const availabilityHospital = document.querySelector("#availability-hospital");
    if (availabilityHospital) {
      availabilityHospital.replaceChildren(element("option", "", "Select hospital"));
      availabilityHospital.options[0].value = "";
      hospitals.forEach((hospital) => {
        const option = element("option", "", hospital.name);
        option.value = hospital.hospital_id;
        availabilityHospital.append(option);
      });
    }
    bedReports = beds.items;
    staffReports = staff.items;
    ambulanceReports = ambulances.items;
    renderSummary(summary);
    applyDirectoryQuery();
    filterHospitals();
    filterResources();
    renderContacts(contacts.items);
    renderFirstAid(firstAid.items);
    applyRequestQuery();
  } catch (error) {
    showToast(`HealthAlert data could not be loaded: ${error.message}`);
    document.querySelectorAll(".loading-card, .loading-row").forEach((node) => {
      node.textContent = "Could not load data. Check the connection and reload.";
      node.classList.add("inline-error");
    });
  }
}

function populateRequestHospitalSelects() {
  document.querySelectorAll(".request-hospital").forEach((select) => {
    const isOptional = select.form.id === "ambulance-request-form";
    const requiresHospital = select.form.id !== "appointment-request-form";
    const selected = select.value;
    select.replaceChildren();
    const placeholder = element("option", "", isOptional ? "Not known / not selected" : "Select hospital");
    placeholder.value = "";
    select.append(placeholder);
    hospitals.filter((hospital) =>
      (!requiresHospital || hospital.facility_type.toLocaleLowerCase().includes("hospital")) &&
      (!select.form.elements.district.value || hospital.district === select.form.elements.district.value)
    ).forEach((hospital) => {
      const option = element("option", "", hospital.name);
      option.value = hospital.hospital_id;
      select.append(option);
    });
    if ([...select.options].some((option) => option.value === selected)) select.value = selected;
  });
}

function populateDirectoryFilters() {
  const typeFilter = document.querySelector("#facility-type-filter");
  const serviceFilter = document.querySelector("#service-filter");
  if (!typeFilter || !serviceFilter) return;
  [...new Set(hospitals.map((hospital) => hospital.facility_type))].sort((a, b) => a.localeCompare(b))
    .forEach((type) => typeFilter.append(element("option", "", type)));
  [...new Set(hospitals.flatMap((hospital) => hospital.services || []))].sort((a, b) => a.localeCompare(b))
    .forEach((service) => serviceFilter.append(element("option", "", service)));
}

function applyDirectoryQuery() {
  const params = new URLSearchParams(window.location.search);
  if (hospitalSearch) hospitalSearch.value = params.get("q") || "";
  if (districtFilter) districtFilter.value = params.get("district") || "";
  const typeFilter = document.querySelector("#facility-type-filter");
  const serviceFilter = document.querySelector("#service-filter");
  if (typeFilter) typeFilter.value = params.get("type") || "";
  if (serviceFilter) serviceFilter.value = params.get("service") || "";
}

function populateResourceFilters() {
  const hospitalFilter = document.querySelector("#resource-hospital-filter");
  if (!hospitalFilter) return;
  const allHospitals = element("option", "", "All hospitals");
  allHospitals.value = "";
  hospitalFilter.replaceChildren(allHospitals);
  hospitals.filter((hospital) => hospital.facility_type.toLocaleLowerCase().includes("hospital"))
    .forEach((hospital) => {
      const option = element("option", "", hospital.name);
      option.value = hospital.hospital_id;
      hospitalFilter.append(option);
    });
}

function filterResources() {
  const district = document.querySelector("#resource-district-filter")?.value || "";
  const hospitalId = document.querySelector("#resource-hospital-filter")?.value || "";
  const allowed = new Set(hospitals.filter((hospital) =>
    (!district || hospital.district === district) &&
    (!hospitalId || hospital.hospital_id === hospitalId)
  ).map((hospital) => hospital.hospital_id));
  renderBeds(bedReports.filter((record) => allowed.has(record.hospital_id)));
  renderStaff(staffReports.filter((record) => allowed.has(record.hospital_id)));
  renderAmbulances(ambulanceReports.filter((record) => allowed.has(record.hospital_id)));
}

function applyRequestQuery() {
  const params = new URLSearchParams(window.location.search);
  const hospitalId = params.get("hospital_id");
  const district = params.get("district");
  if (hospitalId || district) {
    const hospital = hospitals.find((row) => row.hospital_id === hospitalId);
    document.querySelectorAll(".request-district").forEach((select) => {
      select.value = district || hospital?.district || "";
    });
    populateRequestHospitalSelects();
    document.querySelectorAll(".request-hospital").forEach((select) => {
      if (hospitalId && [...select.options].some((option) => option.value === hospitalId)) {
        select.value = hospitalId;
      }
    });
  }
  const requestType = params.get("type");
  const targetId = {
    beds: "bed-request",
    ambulances: "ambulance-request",
    appointments: "appointment-request",
  }[requestType];
  if (targetId) document.getElementById(targetId)?.scrollIntoView({ block: "start" });
}

document.querySelectorAll(".request-district").forEach((select) =>
  select.addEventListener("change", populateRequestHospitalSelects)
);

function showRequestResult(message, reference) {
  const result = document.querySelector("#request-result");
  if (!result) return;
  result.replaceChildren(element("strong", "", message));
  if (reference) {
    result.append(element("p", "", `Reference number: ${reference}`));
    const link = element("a", "text-link", "Track this request →");
    link.href = "/track";
    result.append(link);
  }
  result.className = "form-alert success";
  result.hidden = false;
  result.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function bindRequestForm(formId, endpoint, numericFields = []) {
  const form = document.querySelector(formId);
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const payload = Object.fromEntries(new FormData(form).entries());
    numericFields.forEach((field) => { payload[field] = Number(payload[field]); });
    try {
      const response = await fetch(endpoint, {
        method: "POST",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
          "X-CSRF-Token": patientCsrfToken,
        },
        body: JSON.stringify(payload),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error?.message || `Request failed (${response.status})`);
      showRequestResult(result.message, result.request.reference_number);
      form.reset();
      populateRequestHospitalSelects();
    } catch (error) {
      const message = error instanceof Error && error.message.trim()
        ? error.message.trim()
        : "Reload the page and try again. Contact the administrator if it continues.";
      showToast(`Request could not be submitted: ${message}`);
    }
  });
}

bindRequestForm("#bed-request-form", "/api/requests/beds");
bindRequestForm("#ambulance-request-form", "/api/requests/ambulances", ["people_count"]);
bindRequestForm("#appointment-request-form", "/api/requests/appointments");

document.querySelector("#appointment-availability-form")?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = Object.fromEntries(new FormData(event.currentTarget).entries());
  const query = new URLSearchParams(values);
  const output = document.querySelector("#appointment-availability-result");
  output.classList.remove("inline-error");
  output.textContent = "Checking the requested appointment slot…";
  try {
    const result = await api(`/api/appointments/availability?${query}`);
    output.textContent = result.configured
      ? `${result.available} of ${result.capacity} appointment slots available at ${result.hospital_name} for ${result.department}, ${result.date} at ${result.time}.`
      : result.message;
  } catch (error) {
    output.textContent = error.message;
    output.classList.add("inline-error");
  }
});

hospitalSearch?.addEventListener("input", filterHospitals);
districtFilter?.addEventListener("change", filterHospitals);
document.querySelector("#facility-type-filter")?.addEventListener("change", filterHospitals);
document.querySelector("#service-filter")?.addEventListener("change", filterHospitals);
document.querySelector("#resource-district-filter")?.addEventListener("change", filterResources);
document.querySelector("#resource-hospital-filter")?.addEventListener("change", filterResources);
loadDashboard();
if (bedsList || ambulanceList) setInterval(async () => {
  try {
    const [beds, ambulances] = await Promise.all([api("/api/beds"), api("/api/ambulances")]);
    bedReports = beds.items;
    ambulanceReports = ambulances.items;
    filterResources();
  } catch (error) {
    showToast(`Resource availability could not be refreshed: ${error.message}`);
  }
}, 15000);

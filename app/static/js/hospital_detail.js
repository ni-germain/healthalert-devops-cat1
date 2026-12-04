const detailRoot = document.querySelector("#facility-detail");
const facilityName = document.querySelector("#facility-name");
const facilitySubtitle = document.querySelector("#facility-subtitle");
const facilityFields = document.querySelector("#facility-fields");
const facilitySources = document.querySelector("#facility-sources");
const facilityResources = document.querySelector("#facility-resources");
const facilityError = document.querySelector("#facility-error");

const makeElement = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

function addField(label, value) {
  const row = makeElement("div", "detail-row");
  row.append(makeElement("strong", "", label), makeElement("span", "", value || "Not reported"));
  facilityFields.append(row);
}

function addSource(label, url) {
  if (!url) return;
  const link = makeElement("a", "first-aid-source", `${label} ↗`);
  link.href = url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  facilitySources.append(link);
}

function resourceDescription(label, record, value) {
  const row = makeElement("div", "detail-row");
  const detail = record.report_status === "reported"
    ? `${value} · updated ${record.last_updated ? new Date(record.last_updated).toLocaleString() : "time not reported"}${record.updated_by ? ` by ${record.updated_by}` : ""}`
    : "Not reported · awaiting hospital update";
  row.append(makeElement("strong", "", label), makeElement("span", "", detail));
  facilityResources.append(row);
}

function requestLink(type, hospital) {
  const query = new URLSearchParams({ type, district: hospital.district });
  if (hospital.facility_type.toLocaleLowerCase().includes("hospital")) {
    query.set("hospital_id", hospital.hospital_id);
  }
  return `/requests?${query}`;
}

async function loadFacility() {
  try {
    const response = await fetch(`/api/hospitals/${encodeURIComponent(detailRoot.dataset.hospitalId)}`, {
      headers: { Accept: "application/json" },
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error?.message || `Request failed (${response.status})`);
    const { hospital, resources } = result;
    facilityName.textContent = hospital.name;
    facilitySubtitle.textContent = `${hospital.facility_type} · ${hospital.district}`;
    facilityFields.replaceChildren();
    facilitySources.replaceChildren();
    facilityResources.replaceChildren();

    addField("Facility type", hospital.facility_type);
    addField("District", hospital.district);
    addField("Sector", hospital.sector);
    addField("Cell", hospital.cell);
    addField("Physical address", hospital.physical_address);
    addField("Public telephone", hospital.contact_phone);
    addField("Services", hospital.services?.length ? hospital.services.join(", ") : null);
    addField("Operating information", hospital.operating_status);
    addField("Verification status", hospital.verification_note || "Listed in the Ministry of Health hospital directory.");
    addField("Source checked", hospital.source_checked_at?.slice(0, 10));

    addSource("Facility source", hospital.source_url);
    addSource("Official facility website", hospital.website);
    addSource("Services source", hospital.services_source_url);
    addSource("Operating information source", hospital.operating_status_source_url);
    addSource("Telephone source", hospital.contact_source_url);

    resourceDescription(
      "Beds",
      resources.beds,
      resources.beds.report_status === "reported"
        ? `${resources.beds.total_beds} total · ${resources.beds.occupied_beds} occupied · ${resources.beds.reserved_beds} reserved · ${resources.beds.available_beds} available`
        : "",
    );
    if (resources.beds.report_status === "reported") {
      resourceDescription(
        "ICU and emergency beds",
        resources.beds,
        `ICU ${resources.beds.icu_total} total, ${resources.beds.icu_available} available · Emergency ${resources.beds.emergency_total} total, ${resources.beds.emergency_available} available`,
      );
    }
    resourceDescription(
      "Doctors and nurses",
      resources.medical_staff,
      resources.medical_staff.report_status === "reported"
        ? `${resources.medical_staff.doctors_on_duty} doctors · ${resources.medical_staff.nurses_on_duty} nurses · ${resources.medical_staff.specialists_on_duty} specialists on duty`
        : "",
    );
    resourceDescription(
      "Ambulances",
      resources.ambulances,
      resources.ambulances.report_status === "reported"
        ? `${resources.ambulances.total_ambulances} total · ${resources.ambulances.available} available · ${resources.ambulances.assigned} assigned · ${resources.ambulances.responding} responding · ${resources.ambulances.maintenance} under maintenance`
        : "",
    );
    if (resources.medical_staff.report_status === "reported" && resources.medical_staff.departments?.length) {
      addField(
        "Reported departments",
        resources.medical_staff.departments.map((department) =>
          `${department.name}: ${department.doctors_on_duty} doctors, ${department.nurses_on_duty} nurses, ${department.specialists_on_duty} specialists`
        ).join("; "),
      );
    }

    document.querySelectorAll("[data-service-link]").forEach((link) => {
      const type = link.dataset.serviceLink;
      link.href = requestLink(type, hospital);
      if (type === "beds" && !hospital.facility_type.toLocaleLowerCase().includes("hospital")) {
        link.hidden = true;
      }
    });
  } catch (error) {
    facilityName.textContent = "Facility information unavailable";
    facilitySubtitle.textContent = "The requested directory record could not be loaded.";
    facilityError.textContent = error.message;
    facilityError.hidden = false;
    facilityFields.replaceChildren();
    facilitySources.replaceChildren();
    facilityResources.replaceChildren();
  }
}

loadFacility();

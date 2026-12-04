from scripts.import_mmi_facilities import (
    _parse_provider,
    merge_facilities,
    parse_page,
)


def test_mmi_directory_parser_extracts_only_source_reported_facility_details():
    html = """
    <a href="/partners/private-health-facilities/?tx_news_pi1%5BcurrentPage%5D=3">3</a>
    <div class="col-12 mabo8 name txt_content" data-discipline="Private Hospitals">
      <p class="txt_subtitle_impact">EXAMPLE HOSPITAL</p>
      <div class="col-md-3">Gasabo - Kacyiru</div>
      <span class="label">Private Hospitals</span>
      <div>TEL: 0788123456</div>
    </div>
    """
    entries, pages = parse_page(html)
    record = _parse_provider(entries[0], "2026-12-04")

    assert pages == {1, 3}
    assert record["name"] == "EXAMPLE HOSPITAL"
    assert record["district"] == "Gasabo"
    assert record["sector"] == "Kacyiru"
    assert record["facility_type"] == "Private Hospital"
    assert record["contact_phone"] == "0788123456"
    assert record["cell"] is None
    assert record["physical_address"] is None
    assert record["services"] == []
    assert record["verification_status"] == "institutional_provider_directory"


def test_mmi_import_excludes_optical_retail_and_non_kigali_entries():
    entries = [
        {
            "category": "Optical products",
            "text": ["Optical Shop", "Gasabo - Remera", "Optical products"],
        },
        {
            "category": "General clinics",
            "text": ["Clinic Outside Kigali", "Huye - Ngoma", "General clinics"],
        },
    ]

    assert all(_parse_provider(entry, "2026-12-04") is None for entry in entries)


def test_directory_merge_is_idempotent_by_identity_and_keeps_branches_distinct():
    source = {
        "hospital_id": "rw-provider-example",
        "name": "Example Clinic",
        "facility_type": "General Clinic",
        "district": "Gasabo",
        "sector": "Remera",
    }
    branch = {
        **source,
        "hospital_id": "rw-provider-example-branch",
        "sector": "Kacyiru",
    }

    once, inserted = merge_facilities([], [source, dict(source), branch])
    twice, inserted_again = merge_facilities(once, [source, branch])

    assert inserted == 2
    assert inserted_again == 0
    assert len(twice) == 2

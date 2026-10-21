import yaml
from pathlib import Path

JOIN_FILE = Path("schema/curated_datamodels/joins/join_relations.yaml")
with open(JOIN_FILE, "r", encoding="utf-8") as f:
    doc = yaml.safe_load(f)

existing_names = set(j["name"] for j in doc.get("joins", []))

new_joins = [
    # 1. Intra-Community Joins
    {
        "name": "dim_facility_to_dim_facility_type",
        "from_table": "dim_facility",
        "from_column": "facility_type_id",
        "to_table": "dim_facility_type",
        "to_column": "facility_type_id",
        "cardinality": "many_to_one",
        "usage": "Join dim_facility to dim_facility_type via facility_type_id to resolve facility taxonomy and service norms."
    },
    {
        "name": "dim_facility_to_dim_geography",
        "from_table": "dim_facility",
        "from_column": "geography_id",
        "to_table": "dim_geography",
        "to_column": "geography_id",
        "cardinality": "many_to_one",
        "usage": "Join dim_facility to dim_geography via geography_id to resolve facility district, mandal, and village locations."
    },
    {
        "name": "dim_facility_school_to_dim_facility",
        "from_table": "dim_facility_school",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "one_to_one",
        "usage": "Join dim_facility_school 1:1 to dim_facility via canonical_facility_id to access school-specific attributes."
    },
    {
        "name": "dim_facility_hospital_to_dim_facility",
        "from_table": "dim_facility_hospital",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "one_to_one",
        "usage": "Join dim_facility_hospital 1:1 to dim_facility via canonical_facility_id to access healthcare and bed capacity attributes."
    },
    {
        "name": "dim_facility_anganwadi_to_dim_facility",
        "from_table": "dim_facility_anganwadi",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "one_to_one",
        "usage": "Join dim_facility_anganwadi 1:1 to dim_facility via canonical_facility_id to access Anganwadi centre attributes."
    },
    {
        "name": "dim_facility_phc_to_dim_facility",
        "from_table": "dim_facility_phc",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "one_to_one",
        "usage": "Join dim_facility_phc 1:1 to dim_facility via canonical_facility_id to access PHC service availability attributes."
    },
    {
        "name": "dim_facility_park_to_dim_facility",
        "from_table": "dim_facility_park",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "one_to_one",
        "usage": "Join dim_facility_park 1:1 to dim_facility via canonical_facility_id to access park and open space attributes."
    },
    {
        "name": "dim_facility_community_center_to_dim_facility",
        "from_table": "dim_facility_community_center",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "one_to_one",
        "usage": "Join dim_facility_community_center 1:1 to dim_facility via canonical_facility_id to access hall and seating attributes."
    },
    {
        "name": "dim_facility_fps_to_dim_facility",
        "from_table": "dim_facility_fps",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "one_to_one",
        "usage": "Join dim_facility_fps 1:1 to dim_facility via canonical_facility_id to access Fair Price Shop attributes."
    },
    {
        "name": "dim_facility_blood_bank_to_dim_facility",
        "from_table": "dim_facility_blood_bank",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "one_to_one",
        "usage": "Join dim_facility_blood_bank 1:1 to dim_facility via canonical_facility_id to access blood bank storage attributes."
    },
    {
        "name": "dim_facility_community_hostel_to_dim_facility",
        "from_table": "dim_facility_community_hostel",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "one_to_one",
        "usage": "Join dim_facility_community_hostel 1:1 to dim_facility via canonical_facility_id to access student hostel attributes."
    },
    {
        "name": "dim_facility_worship_to_dim_facility",
        "from_table": "dim_facility_worship",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "one_to_one",
        "usage": "Join dim_facility_worship 1:1 to dim_facility via canonical_facility_id to access temple and endowments attributes."
    },
    {
        "name": "dim_facility_reservoir_to_dim_facility",
        "from_table": "dim_facility_reservoir",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "one_to_one",
        "usage": "Join dim_facility_reservoir 1:1 to dim_facility via canonical_facility_id to access water source attributes."
    },
    {
        "name": "fact_facility_service_to_dim_facility",
        "from_table": "fact_facility_service",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_service to dim_facility via canonical_facility_id to resolve facility profile."
    },
    {
        "name": "fact_facility_access_to_dim_facility",
        "from_table": "fact_facility_access",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_access to dim_facility via canonical_facility_id to link access catchment to facility."
    },
    {
        "name": "fact_facility_service_rbk_to_dim_facility",
        "from_table": "fact_facility_service_rbk",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_service_rbk to dim_facility via canonical_facility_id to resolve RBK facility profile."
    },
    {
        "name": "fact_facility_access_rbk_to_dim_facility",
        "from_table": "fact_facility_access_rbk",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_access_rbk to dim_facility via canonical_facility_id to analyze RBK catchment."
    },
    {
        "name": "fact_facility_anganwadi_service_to_dim_facility",
        "from_table": "fact_facility_anganwadi_service",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_anganwadi_service to dim_facility via canonical_facility_id to resolve Anganwadi facility profile."
    },
    {
        "name": "fact_facility_angwanwadi_access_to_dim_facility",
        "from_table": "fact_facility_angwanwadi_access",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_angwanwadi_access to dim_facility via canonical_facility_id to analyze Anganwadi catchment."
    },
    {
        "name": "fact_facility_coverage_angwanwadi_to_dim_facility",
        "from_table": "fact_facility_coverage_angwanwadi",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_coverage_angwanwadi to dim_facility via canonical_facility_id to resolve Anganwadi coverage."
    },
    {
        "name": "fact_facility_service_phc_to_dim_facility",
        "from_table": "fact_facility_service_phc",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_service_phc to dim_facility via canonical_facility_id to resolve PHC capacity and clinical metrics."
    },
    {
        "name": "fact_facility_access_phc_to_dim_facility",
        "from_table": "fact_facility_access_phc",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_access_phc to dim_facility via canonical_facility_id to analyze PHC accessibility."
    },
    {
        "name": "fact_facility_coverage_phc_to_dim_facility",
        "from_table": "fact_facility_coverage_phc",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_coverage_phc to dim_facility via canonical_facility_id to analyze PHC catchment coverage."
    },
    {
        "name": "fact_facility_access_fps_to_dim_facility",
        "from_table": "fact_facility_access_fps",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_access_fps to dim_facility via canonical_facility_id to analyze ration shop accessibility."
    },
    {
        "name": "fact_facility_service_fps_to_dim_facility",
        "from_table": "fact_facility_service_fps",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_service_fps to dim_facility via canonical_facility_id to analyze PDS commodity distribution."
    },
    {
        "name": "fact_facility_coverage_fps_to_dim_facility",
        "from_table": "fact_facility_coverage_fps",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_coverage_fps to dim_facility via canonical_facility_id to analyze Fair Price Shop coverage."
    },
    {
        "name": "fact_facility_access_blood_bank_to_dim_facility",
        "from_table": "fact_facility_access_blood_bank",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_access_blood_bank to dim_facility via canonical_facility_id to analyze blood bank emergency transit."
    },
    {
        "name": "fact_facility_coverage_blood_bank_to_dim_facility",
        "from_table": "fact_facility_coverage_blood_bank",
        "from_column": "canonical_facility_id",
        "to_table": "dim_facility",
        "to_column": "canonical_facility_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_coverage_blood_bank to dim_facility via canonical_facility_id to analyze blood bank regional coverage."
    },

    # 2. Fact to Geography Joins
    {
        "name": "fact_facility_service_to_dim_geography",
        "from_table": "fact_facility_service",
        "from_column": "geography_id",
        "to_table": "dim_geography",
        "to_column": "geography_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_service to dim_geography via geography_id to aggregate service footfall geographically."
    },
    {
        "name": "fact_facility_access_to_dim_geography",
        "from_table": "fact_facility_access",
        "from_column": "geography_id",
        "to_table": "dim_geography",
        "to_column": "geography_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_access to dim_geography via geography_id to analyze habitation accessibility."
    },
    {
        "name": "fact_facility_service_rbk_to_dim_geography",
        "from_table": "fact_facility_service_rbk",
        "from_column": "geography_id",
        "to_table": "dim_geography",
        "to_column": "geography_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_service_rbk to dim_geography via geography_id to aggregate RBK agricultural metrics geographically."
    },
    {
        "name": "fact_facility_access_rbk_to_dim_geography",
        "from_table": "fact_facility_access_rbk",
        "from_column": "geography_id",
        "to_table": "dim_geography",
        "to_column": "geography_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_access_rbk to dim_geography via geography_id to evaluate farmer distance to RBK."
    },
    {
        "name": "fact_facility_angwanwadi_access_to_dim_geography",
        "from_table": "fact_facility_angwanwadi_access",
        "from_column": "geography_id",
        "to_table": "dim_geography",
        "to_column": "geography_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_angwanwadi_access to dim_geography via geography_id to evaluate village nutrition accessibility."
    },
    {
        "name": "fact_facility_coverage_angwanwadi_to_dim_geography",
        "from_table": "fact_facility_coverage_angwanwadi",
        "from_column": "geography_id",
        "to_table": "dim_geography",
        "to_column": "geography_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_coverage_angwanwadi to dim_geography via geography_id to aggregate Anganwadi coverage geographically."
    },
    {
        "name": "fact_facility_service_phc_to_dim_geography",
        "from_table": "fact_facility_service_phc",
        "from_column": "geography_id",
        "to_table": "dim_geography",
        "to_column": "geography_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_service_phc to dim_geography via geography_id to analyze doctor and bed distribution geographically."
    },
    {
        "name": "fact_facility_access_phc_to_dim_geography",
        "from_table": "fact_facility_access_phc",
        "from_column": "geography_id",
        "to_table": "dim_geography",
        "to_column": "geography_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_access_phc to dim_geography via geography_id to evaluate healthcare transit distances."
    },
    {
        "name": "fact_facility_coverage_phc_to_dim_geography",
        "from_table": "fact_facility_coverage_phc",
        "from_column": "geography_id",
        "to_table": "dim_geography",
        "to_column": "geography_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_coverage_phc to dim_geography via geography_id to aggregate PHC healthcare coverage."
    },
    {
        "name": "fact_facility_access_fps_to_dim_geography",
        "from_table": "fact_facility_access_fps",
        "from_column": "geography_id",
        "to_table": "dim_geography",
        "to_column": "geography_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_access_fps to dim_geography via geography_id to evaluate ration shop transit distances."
    },
    {
        "name": "fact_facility_coverage_fps_to_dim_geography",
        "from_table": "fact_facility_coverage_fps",
        "from_column": "geography_id",
        "to_table": "dim_geography",
        "to_column": "geography_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_coverage_fps to dim_geography via geography_id to aggregate ration coverage."
    },
    {
        "name": "fact_facility_access_blood_bank_to_dim_geography",
        "from_table": "fact_facility_access_blood_bank",
        "from_column": "geography_id",
        "to_table": "dim_geography",
        "to_column": "geography_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_access_blood_bank to dim_geography via geography_id to evaluate blood bank transit."
    },
    {
        "name": "fact_facility_coverage_blood_bank_to_dim_geography",
        "from_table": "fact_facility_coverage_blood_bank",
        "from_column": "geography_id",
        "to_table": "dim_geography",
        "to_column": "geography_id",
        "cardinality": "many_to_one",
        "usage": "Join fact_facility_coverage_blood_bank to dim_geography via geography_id to aggregate blood bank coverage."
    },
    {
        "name": "dim_facility_worship_to_dim_geography",
        "from_table": "dim_facility_worship",
        "from_column": "geography_id",
        "to_table": "dim_geography",
        "to_column": "geography_id",
        "cardinality": "many_to_one",
        "usage": "Join dim_facility_worship to dim_geography via geography_id to resolve temple location."
    },

    # 3. Cross-Database Joins (Community 360 <-> Citizen 360)
    {
        "name": "dim_geography_to_dim_district",
        "from_table": "dim_geography",
        "from_column": "district_name",
        "to_table": "dim_district",
        "to_column": "district_name",
        "cardinality": "many_to_one",
        "usage": "Join ap_community360.dim_geography to ap_citizen360.dim_district via district_name to bridge community places to citizen administrative districts."
    },
    {
        "name": "dim_geography_to_dim_mandal",
        "from_table": "dim_geography",
        "from_column": "mandal_name",
        "to_table": "dim_mandal",
        "to_column": "mandal_name",
        "cardinality": "many_to_one",
        "usage": "Join ap_community360.dim_geography to ap_citizen360.dim_mandal via mandal_name to bridge community places to citizen administrative mandals."
    },
    {
        "name": "dim_geography_to_dim_village",
        "from_table": "dim_geography",
        "from_column": "geography_id",
        "to_table": "dim_village",
        "to_column": "village_id",
        "cardinality": "one_to_one",
        "usage": "Join ap_community360.dim_geography to ap_citizen360.dim_village via geography_id / village_id to establish the shared conformed place bridge."
    },
    {
        "name": "fact_facility_angwanwadi_access_to_dim_household",
        "from_table": "fact_facility_angwanwadi_access",
        "from_column": "household_id",
        "to_table": "dim_household",
        "to_column": "household_id",
        "cardinality": "many_to_one",
        "usage": "Join ap_community360.fact_facility_angwanwadi_access to ap_citizen360.dim_household via household_id to connect citizen families with their assigned Anganwadi centre."
    },
    {
        "name": "fact_facility_access_fps_to_dim_household",
        "from_table": "fact_facility_access_fps",
        "from_column": "household_id",
        "to_table": "dim_household",
        "to_column": "household_id",
        "cardinality": "many_to_one",
        "usage": "Join ap_community360.fact_facility_access_fps to ap_citizen360.dim_household via household_id to link citizen households to their Fair Price Shop."
    },
    {
        "name": "fact_facility_access_blood_bank_to_dim_household",
        "from_table": "fact_facility_access_blood_bank",
        "from_column": "household_id",
        "to_table": "dim_household",
        "to_column": "household_id",
        "cardinality": "many_to_one",
        "usage": "Join ap_community360.fact_facility_access_blood_bank to ap_citizen360.dim_household via household_id to evaluate household transit time to emergency blood banks."
    },
    {
        "name": "fact_facility_service_fps_to_dim_person",
        "from_table": "fact_facility_service_fps",
        "from_column": "beneficiary_id",
        "to_table": "dim_person",
        "to_column": "person_id",
        "cardinality": "many_to_one",
        "usage": "Join ap_community360.fact_facility_service_fps to ap_citizen360.dim_person via beneficiary_id / person_id to connect PDS ration disbursements with citizen demographics."
    },
    {
        "name": "fact_facility_service_fps_to_dim_scheme",
        "from_table": "fact_facility_service_fps",
        "from_column": "scheme_id",
        "to_table": "dim_scheme",
        "to_column": "scheme_id",
        "cardinality": "many_to_one",
        "usage": "Join ap_community360.fact_facility_service_fps to ap_citizen360.dim_scheme via scheme_id to resolve welfare scheme details for subsidized commodities."
    }
]

added_count = 0
for j in new_joins:
    if j["name"] not in existing_names:
        doc["joins"].append(j)
        existing_names.add(j["name"])
        added_count += 1

with open(JOIN_FILE, "w", encoding="utf-8") as f:
    yaml.dump(doc, f, sort_keys=False, width=120, allow_unicode=True)

print(f"Added {added_count} new joins to {JOIN_FILE}. Total joins now: {len(doc['joins'])}")

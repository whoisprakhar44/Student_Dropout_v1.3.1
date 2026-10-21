import json

extra_order4 = [
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_person, ap_citizen360.dim_district, ap_community360.dim_facility_hospital, ap_community360.fact_facility_service",
        "question": "What is the total patient footfall in district hospitals for female citizens, grouped by district name?",
        "sql": "SELECT d.district_name, SUM(s.footfall) as total_female_footfall FROM ap_community360.fact_facility_service s JOIN ap_community360.dim_facility_hospital h ON s.canonical_facility_id = h.canonical_facility_id JOIN ap_citizen360.dim_district d ON s.geography_id = d.district_id JOIN ap_citizen360.dim_person p ON d.district_id = p.district_id WHERE h.facility_level = 'DISTRICT_HOSPITAL' AND p.gender = 'Female' GROUP BY d.district_name;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_student, ap_citizen360.dim_mandal, ap_community360.dim_facility_school, ap_community360.dim_facility",
        "question": "Count the number of secondary school students enrolled in Telugu medium schools with functional libraries, grouped by mandal name.",
        "sql": "SELECT m.mandal_name, COUNT(st.student_record_id) as telugu_students_count FROM ap_citizen360.dim_student st JOIN ap_citizen360.dim_mandal m ON st.mandal_id = m.mandal_id JOIN ap_community360.dim_facility_school sch ON st.udise_code = sch.udise_plus_code JOIN ap_community360.dim_facility f ON sch.canonical_facility_id = f.canonical_facility_id WHERE sch.medium_of_instruction = 'TELUGU' AND sch.has_library = True GROUP BY m.mandal_name;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_person, ap_citizen360.dim_district, ap_community360.dim_facility_fps, ap_community360.fact_facility_service_fps",
        "question": "Calculate the total sugar quantity in kilograms distributed to ST beneficiaries at Fair Price Shops, grouped by district name.",
        "sql": "SELECT d.district_name, SUM(s.commodity_quantity) as total_sugar_kg FROM ap_community360.fact_facility_service_fps s JOIN ap_citizen360.dim_person p ON s.beneficiary_id = p.person_id JOIN ap_citizen360.dim_district d ON p.district_id = d.district_id JOIN ap_community360.dim_facility_fps fps ON s.canonical_facility_id = fps.canonical_facility_id WHERE p.social_category = 'ST' AND s.commodity_code = 'SUGAR' GROUP BY d.district_name;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_household, ap_citizen360.dim_person, ap_community360.dim_facility_anganwadi, ap_community360.fact_facility_angwanwadi_access",
        "question": "Find the count of female headed households residing within 1 km of an Anganwadi centre having regular milk supply.",
        "sql": "SELECT COUNT(DISTINCT h.household_id) as female_headed_hh_count FROM ap_community360.fact_facility_angwanwadi_access a JOIN ap_citizen360.dim_household h ON a.household_id = h.household_id JOIN ap_citizen360.dim_person p ON h.head_of_household_person_id = p.person_id JOIN ap_community360.dim_facility_anganwadi awc ON a.canonical_facility_id = awc.canonical_facility_id WHERE p.gender = 'Female' AND awc.has_milk_supply = 'YES' AND a.distance_km <= 1.0;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_agriculture_profile, ap_citizen360.dim_district, ap_community360.dim_facility, ap_community360.fact_facility_service_rbk",
        "question": "Calculate the total fertilizer and seed throughput units supplied at Rythu Bharosa Kendrams to small farmers, grouped by district name.",
        "sql": "SELECT d.district_name, SUM(r.throughput_units) as total_throughput FROM ap_community360.fact_facility_service_rbk r JOIN ap_community360.dim_facility f ON r.canonical_facility_id = f.canonical_facility_id JOIN ap_citizen360.dim_district d ON r.geography_id = d.district_id JOIN ap_citizen360.dim_agriculture_profile a ON d.district_id = a.district_id WHERE a.farmer_type = 'Small' GROUP BY d.district_name;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_household, ap_citizen360.dim_district, ap_community360.dim_facility_fps, ap_community360.fact_facility_coverage_fps",
        "question": "What is the total population served by Fair Price Shops operating in rural habitations, grouped by district name and ration card type?",
        "sql": "SELECT d.district_name, h.ration_card_type, SUM(cov.population_served) as covered_pop FROM ap_community360.fact_facility_coverage_fps cov JOIN ap_community360.dim_facility_fps fps ON cov.canonical_facility_id = fps.canonical_facility_id JOIN ap_citizen360.dim_district d ON cov.geography_id = d.district_id JOIN ap_citizen360.dim_household h ON d.district_id = h.district_id WHERE fps.fps_type = 'RURAL_FPS' GROUP BY d.district_name, h.ration_card_type;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_person, ap_citizen360.dim_district, ap_community360.dim_facility_hospital, ap_community360.dim_facility",
        "question": "Count the number of senior citizens (age >= 60) residing in districts with 24x7 government hospitals having ambulance support.",
        "sql": "SELECT d.district_name, COUNT(p.person_id) as senior_citizens_count FROM ap_citizen360.dim_person p JOIN ap_citizen360.dim_district d ON p.district_id = d.district_id JOIN ap_community360.dim_facility f ON d.district_id = f.geography_id JOIN ap_community360.dim_facility_hospital h ON f.canonical_facility_id = h.canonical_facility_id WHERE p.age >= 60 AND h.ownership = 'GOVERNMENT' AND h.is_24x7 = True AND h.has_ambulance = True GROUP BY d.district_name;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_student, ap_citizen360.dim_person, ap_community360.dim_facility_school, ap_community360.dim_geography",
        "question": "Find the count of male students attending secondary schools with computer labs in Visakhapatnam district.",
        "sql": "SELECT g.mandal_name, COUNT(st.student_record_id) as student_count FROM ap_citizen360.dim_student st JOIN ap_citizen360.dim_person p ON st.person_id = p.person_id JOIN ap_community360.dim_facility_school sch ON st.udise_code = sch.udise_plus_code JOIN ap_community360.dim_geography g ON sch.canonical_facility_id = g.geo_business_key WHERE g.district_name = 'Visakhapatnam' AND p.gender = 'Male' AND sch.has_computer_lab = True GROUP BY g.mandal_name;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_person, ap_citizen360.dim_mandal, ap_community360.dim_facility_worship, ap_community360.dim_facility",
        "question": "Count the number of Hindu citizens residing in mandals with major temples under Endowments Department.",
        "sql": "SELECT m.mandal_name, COUNT(p.person_id) as citizen_count FROM ap_citizen360.dim_person p JOIN ap_citizen360.dim_mandal m ON p.mandal_id = m.mandal_id JOIN ap_community360.dim_facility f ON m.mandal_id = f.geography_id JOIN ap_community360.dim_facility_worship w ON f.canonical_facility_id = w.canonical_facility_id WHERE p.religion = 'Hindu' AND w.under_endowments = 'YES' AND w.temple_classification = 'MAJOR_TEMPLE' GROUP BY m.mandal_name;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_household, ap_citizen360.dim_district, ap_community360.dim_facility_blood_bank, ap_community360.fact_facility_coverage_blood_bank",
        "question": "Calculate the total population outside the 45-minute emergency travel threshold for blood banks, grouped by district name.",
        "sql": "SELECT d.district_name, SUM(cov.population_outside_travel_threshold) as pop_outside_threshold FROM ap_community360.fact_facility_coverage_blood_bank cov JOIN ap_community360.dim_facility_blood_bank bb ON cov.canonical_facility_id = bb.canonical_facility_id JOIN ap_citizen360.dim_district d ON cov.geography_id = d.district_id JOIN ap_citizen360.dim_household h ON d.district_id = h.district_id WHERE bb.operating_24x7_indicator = True GROUP BY d.district_name;"
    },
    {
        "degree": "4",
        "tables": "ap_community360.dim_facility, ap_community360.dim_facility_electricity_epdcl, ap_community360.fact_facility_service_electricity, ap_community360.dim_geography",
        "question": "What is the peak electricity demand in MW and total units served by SCADA-enabled 11KV feeders, grouped by district?",
        "sql": "SELECT g.district_name, SUM(se.peak_demand_mw) as total_peak_mw, SUM(se.units_served_mu) as total_units_mu FROM ap_community360.fact_facility_service_electricity se JOIN ap_community360.dim_facility_electricity_epdcl e ON se.canonical_facility_id = e.canonical_facility_id JOIN ap_community360.dim_facility f ON e.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_geography g ON f.geography_id = g.geography_id WHERE e.is_scada_enabled = True AND e.asset_level = '11KV' GROUP BY g.district_name;"
    },
    {
        "degree": "4",
        "tables": "ap_community360.dim_facility, ap_community360.dim_facility_electricity_epdcl, ap_community360.fact_facility_access_electricity_infra, ap_community360.dim_geography",
        "question": "How many agricultural connections have 24-hour supply availability on town feeders, grouped by circle name?",
        "sql": "SELECT e.circle_name, SUM(acc.agri_connections) as total_agri_connections FROM ap_community360.fact_facility_access_electricity_infra acc JOIN ap_community360.dim_facility_electricity_epdcl e ON acc.canonical_facility_id = e.canonical_facility_id JOIN ap_community360.dim_facility f ON e.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_geography g ON acc.geography_id = g.geography_id WHERE e.is_town_feeder = True AND acc.is_24hr_supply = True GROUP BY e.circle_name;"
    }
]

with open("new_fewshots.jsonl", "r", encoding="utf-8") as f:
    existing = [json.loads(line.strip()) for line in f if line.strip()]

start_id = len(existing) + 1
added = []
for idx, fs in enumerate(extra_order4):
    curr_id = f"{start_id + idx:03d}"
    entry = {
        "id": curr_id,
        "degree": fs["degree"],
        "tables": fs["tables"],
        "question": fs["question"],
        "sql": fs["sql"]
    }
    added.append(entry)

all_fewshots = existing + added

for target_path in ["new_fewshots.jsonl", "new_fewshots.json", "fewshots/new_fewshots.json"]:
    with open(target_path, "w", encoding="utf-8") as out:
        for item in all_fewshots:
            out.write(json.dumps(item) + "\n")
    print(f"Updated {target_path} -> {len(all_fewshots)} total records")


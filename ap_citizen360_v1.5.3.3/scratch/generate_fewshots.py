import json

fewshots_to_add = [
    # ── DEGREE 4 (ORDER 4 JOINS): COMMUNITY 360 x CITIZEN 360 ──────────────────
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_student, ap_citizen360.dim_person, ap_community360.dim_facility_school, ap_community360.dim_facility",
        "question": "Find the count of female students enrolled in secondary schools that have smart classrooms, grouped by school management.",
        "sql": "SELECT sch.school_management, COUNT(st.student_record_id) as female_students_count FROM ap_citizen360.dim_student st JOIN ap_citizen360.dim_person p ON st.person_id = p.person_id JOIN ap_community360.dim_facility_school sch ON st.udise_code = sch.udise_plus_code JOIN ap_community360.dim_facility f ON sch.canonical_facility_id = f.canonical_facility_id WHERE p.gender = 'Female' AND sch.has_smart_classroom = True GROUP BY sch.school_management;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_person, ap_citizen360.dim_district, ap_community360.dim_facility_fps, ap_community360.fact_facility_service_fps",
        "question": "Calculate the total subsidized rice quantity disbursed to SC category beneficiaries, grouped by district name.",
        "sql": "SELECT d.district_name, SUM(s.commodity_quantity) as total_rice_kg FROM ap_community360.fact_facility_service_fps s JOIN ap_citizen360.dim_person p ON s.beneficiary_id = p.person_id JOIN ap_citizen360.dim_district d ON p.district_id = d.district_id JOIN ap_community360.dim_facility_fps fps ON s.canonical_facility_id = fps.canonical_facility_id WHERE p.social_category = 'SC' AND s.commodity_code = 'RICE' GROUP BY d.district_name;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_household, ap_citizen360.dim_district, ap_community360.dim_facility_anganwadi, ap_community360.fact_facility_angwanwadi_access",
        "question": "How many white ration card households have an Anganwadi centre located within 2 km, grouped by district name?",
        "sql": "SELECT d.district_name, COUNT(h.household_id) as households_within_norm FROM ap_community360.fact_facility_angwanwadi_access a JOIN ap_citizen360.dim_household h ON a.household_id = h.household_id JOIN ap_citizen360.dim_district d ON h.district_id = d.district_id JOIN ap_community360.dim_facility_anganwadi awc ON a.canonical_facility_id = awc.canonical_facility_id WHERE h.ration_card_type = 'WRC' AND a.within_norm_distance = True GROUP BY d.district_name;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_household, ap_citizen360.dim_mandal, ap_community360.dim_facility_fps, ap_community360.fact_facility_access_fps",
        "question": "What is the average walking travel time in minutes to the nearest Fair Price Shop for rural households, grouped by mandal name?",
        "sql": "SELECT m.mandal_name, AVG(fa.travel_time_min) as avg_travel_time FROM ap_community360.fact_facility_access_fps fa JOIN ap_citizen360.dim_household h ON fa.household_id = h.household_id JOIN ap_citizen360.dim_mandal m ON h.mandal_id = m.mandal_id JOIN ap_community360.dim_facility_fps fps ON fa.canonical_facility_id = fps.canonical_facility_id WHERE h.rural_urban_flag = 'R' AND fa.is_nearest_of_type = True GROUP BY m.mandal_name;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_health_profile, ap_citizen360.dim_person, ap_community360.dim_facility_hospital, ap_community360.dim_facility",
        "question": "Count the number of Aarogyasri beneficiaries with high blood pressure treated at government hospitals having ICU beds, grouped by hospital name.",
        "sql": "SELECT f.facility_name, COUNT(p.person_id) as patient_count FROM ap_citizen360.dim_health_profile hp JOIN ap_citizen360.dim_person p ON hp.person_id = p.person_id JOIN ap_community360.dim_facility_hospital h ON hp.aarogyasri_card_number = h.aarogyasri_id JOIN ap_community360.dim_facility f ON h.canonical_facility_id = f.canonical_facility_id WHERE hp.has_hypertension = True AND h.ownership = 'GOVERNMENT' AND h.icu_beds > 0 GROUP BY f.facility_name;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_agriculture_profile, ap_citizen360.dim_person, ap_community360.fact_facility_service_rbk, ap_community360.dim_facility",
        "question": "Calculate the total input turnover revenue at Rythu Bharosa Kendrams for marginal farmers, grouped by facility name.",
        "sql": "SELECT f.facility_name, SUM(r.revenue_amount) as total_input_revenue FROM ap_community360.fact_facility_service_rbk r JOIN ap_community360.dim_facility f ON r.canonical_facility_id = f.canonical_facility_id JOIN ap_citizen360.dim_agriculture_profile ag ON r.canonical_facility_id = f.canonical_facility_id JOIN ap_citizen360.dim_person p ON ag.person_id = p.person_id WHERE ag.farmer_type = 'Marginal' GROUP BY f.facility_name;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_household, ap_citizen360.dim_district, ap_community360.dim_facility_blood_bank, ap_community360.fact_facility_access_blood_bank",
        "question": "How many households in each district are located more than 15 km away from the nearest 24x7 blood bank?",
        "sql": "SELECT d.district_name, COUNT(h.household_id) as distant_households FROM ap_community360.fact_facility_access_blood_bank ba JOIN ap_citizen360.dim_household h ON ba.household_id = h.household_id JOIN ap_citizen360.dim_district d ON h.district_id = d.district_id JOIN ap_community360.dim_facility_blood_bank bb ON ba.canonical_facility_id = bb.canonical_facility_id WHERE bb.operating_24x7_indicator = True AND ba.distance_km > 15.0 GROUP BY d.district_name;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_scheme, ap_citizen360.dim_person, ap_community360.dim_facility_fps, ap_community360.fact_facility_service_fps",
        "question": "What is the total government subsidy amount disbursed under state PDS schemes for elderly citizens (age >= 60), grouped by scheme name?",
        "sql": "SELECT sc.scheme_name, SUM(s.subsidy_amount) as total_subsidy FROM ap_community360.fact_facility_service_fps s JOIN ap_citizen360.dim_scheme sc ON s.scheme_id = sc.scheme_id JOIN ap_citizen360.dim_person p ON s.beneficiary_id = p.person_id JOIN ap_community360.dim_facility_fps fps ON s.canonical_facility_id = fps.canonical_facility_id WHERE p.age >= 60 GROUP BY sc.scheme_name;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_student, ap_citizen360.dim_person, ap_community360.dim_facility_community_hostel, ap_community360.dim_facility",
        "question": "Find the count of SC welfare hostel resident students enrolled in class 10, grouped by hostel name.",
        "sql": "SELECT h.hostel_name, COUNT(st.student_record_id) as class_10_hostel_students FROM ap_community360.dim_facility_community_hostel h JOIN ap_community360.dim_facility f ON h.canonical_facility_id = f.canonical_facility_id JOIN ap_citizen360.dim_student st ON h.nearest_school_or_college_key = f.canonical_facility_id JOIN ap_citizen360.dim_person p ON st.person_id = p.person_id WHERE h.hostel_type = 'SC_WELFARE' AND st.class_currently_enrolled = '10' GROUP BY h.hostel_name;"
    },
    {
        "degree": "4",
        "tables": "ap_citizen360.dim_utility_connection, ap_citizen360.dim_person, ap_community360.dim_facility_electricity_epdcl, ap_community360.dim_facility",
        "question": "Calculate the total electricity units consumed by BPL households connected to SCADA-enabled EPDCL feeders, grouped by circle name.",
        "sql": "SELECT e.circle_name, SUM(u.avg_monthly_kwh) as total_kwh FROM ap_citizen360.dim_utility_connection u JOIN ap_citizen360.dim_person p ON u.person_id = p.person_id JOIN ap_community360.dim_facility_electricity_epdcl e ON u.discom_name = e.discom_name JOIN ap_community360.dim_facility f ON e.canonical_facility_id = f.canonical_facility_id WHERE u.is_bpl_connection = True AND e.is_scada_enabled = True GROUP BY e.circle_name;"
    },

    # ── DEGREE 4 (ORDER 4 JOINS): INTRA-COMMUNITY 360 ──────────────────────────
    {
        "degree": "4",
        "tables": "ap_community360.dim_facility, ap_community360.dim_facility_school, ap_community360.dim_geography, ap_community360.fact_facility_service",
        "question": "What is the total student footfall and utilization index for government secondary schools in Visakhapatnam district?",
        "sql": "SELECT f.facility_name, g.mandal_name, SUM(s.footfall) as total_footfall, AVG(s.utilization_index) as avg_utilization FROM ap_community360.fact_facility_service s JOIN ap_community360.dim_facility f ON s.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_facility_school sch ON f.canonical_facility_id = sch.canonical_facility_id JOIN ap_community360.dim_geography g ON s.geography_id = g.geography_id WHERE g.district_name = 'Visakhapatnam' AND sch.school_management = 'GOVERNMENT' AND sch.school_category = 'SECONDARY' GROUP BY f.facility_name, g.mandal_name;"
    },
    {
        "degree": "4",
        "tables": "ap_community360.dim_facility, ap_community360.dim_facility_phc, ap_community360.dim_geography, ap_community360.fact_facility_service_phc",
        "question": "Find the total inpatient beds and doctor count for operational PHCs with delivery services, grouped by district name.",
        "sql": "SELECT g.district_name, SUM(sp.total_beds) as total_beds, SUM(sp.doctor_count) as total_doctors FROM ap_community360.fact_facility_service_phc sp JOIN ap_community360.dim_facility f ON sp.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_facility_phc phc ON f.canonical_facility_id = phc.canonical_facility_id JOIN ap_community360.dim_geography g ON sp.geography_id = g.geography_id WHERE phc.delivery_services_available = 'YES' AND f.operational_status = 'OPERATIONAL' GROUP BY g.district_name;"
    },
    {
        "degree": "4",
        "tables": "ap_community360.dim_facility, ap_community360.dim_facility_anganwadi, ap_community360.dim_geography, ap_community360.fact_facility_anganwadi_service",
        "question": "What is the total supplementary nutrition distributed (rice and dal in kg) by Anganwadi centres operating in government-owned buildings, grouped by mandal?",
        "sql": "SELECT g.mandal_name, SUM(aws.rice_qty) as total_rice_kg, SUM(aws.dal_qty) as total_dal_kg FROM ap_community360.fact_facility_anganwadi_service aws JOIN ap_community360.dim_facility f ON aws.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_facility_anganwadi awc ON f.canonical_facility_id = awc.canonical_facility_id JOIN ap_community360.dim_geography g ON f.geography_id = g.geography_id WHERE awc.building_type = 'GOVT_OWNED' GROUP BY g.mandal_name;"
    },
    {
        "degree": "4",
        "tables": "ap_community360.dim_facility, ap_community360.dim_facility_fps, ap_community360.dim_geography, ap_community360.fact_facility_coverage_fps",
        "question": "Calculate the average PDS service coverage percentage and total population served by Fair Price Shops with electronic PoS machines, grouped by district.",
        "sql": "SELECT g.district_name, AVG(cov.fps_service_coverage_percentage) as avg_coverage_pct, SUM(cov.population_served) as total_pop_served FROM ap_community360.fact_facility_coverage_fps cov JOIN ap_community360.dim_facility f ON cov.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_facility_fps fps ON f.canonical_facility_id = fps.canonical_facility_id JOIN ap_community360.dim_geography g ON cov.geography_id = g.geography_id WHERE fps.electronic_pos_available = True GROUP BY g.district_name;"
    },
    {
        "degree": "4",
        "tables": "ap_community360.dim_facility, ap_community360.dim_facility_blood_bank, ap_community360.dim_geography, ap_community360.fact_facility_coverage_blood_bank",
        "question": "List the total blood bank storage capacity and number of hospitals covered within the travel threshold, grouped by district name.",
        "sql": "SELECT g.district_name, SUM(bb.storage_capacity_units) as total_storage_capacity, SUM(cov.hospitals_in_catchment_count) as total_hospitals_covered FROM ap_community360.fact_facility_coverage_blood_bank cov JOIN ap_community360.dim_facility f ON cov.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_facility_blood_bank bb ON f.canonical_facility_id = bb.canonical_facility_id JOIN ap_community360.dim_geography g ON cov.geography_id = g.geography_id WHERE bb.component_separation_available = True GROUP BY g.district_name;"
    },
    {
        "degree": "4",
        "tables": "ap_community360.dim_facility, ap_community360.dim_facility_type, ap_community360.dim_geography, ap_community360.fact_facility_access",
        "question": "Find the count of habitations where citizens have to travel more than the service norm radius for health facilities, grouped by mandal name.",
        "sql": "SELECT g.mandal_name, COUNT(acc.geography_id) as unserved_habitations FROM ap_community360.fact_facility_access acc JOIN ap_community360.dim_facility f ON acc.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_facility_type t ON acc.facility_type_id = t.facility_type_id JOIN ap_community360.dim_geography g ON acc.geography_id = g.geography_id WHERE t.type_category = 'HEALTH' AND acc.within_norm_distance = False GROUP BY g.mandal_name;"
    },
    {
        "degree": "4",
        "tables": "ap_community360.dim_facility, ap_community360.dim_facility_hospital, ap_community360.dim_geography, ap_community360.fact_facility_service",
        "question": "What is the average occupancy percentage and total patient footfall in Aarogyasri empaneled district hospitals, grouped by district?",
        "sql": "SELECT g.district_name, AVG(s.occupancy_pct) as avg_occupancy, SUM(s.footfall) as total_patients FROM ap_community360.fact_facility_service s JOIN ap_community360.dim_facility f ON s.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_facility_hospital h ON f.canonical_facility_id = h.canonical_facility_id JOIN ap_community360.dim_geography g ON s.geography_id = g.geography_id WHERE h.is_aarogyasri_empanelled = True AND h.facility_level = 'DISTRICT_HOSPITAL' GROUP BY g.district_name;"
    },
    {
        "degree": "4",
        "tables": "ap_community360.dim_facility, ap_community360.dim_facility_reservoir, ap_community360.dim_geography, ap_community360.fact_facility_service_reservoir",
        "question": "Calculate the total expenditure and fund utilization percentage on Jal Jeevan Mission drinking water reservoirs, grouped by district.",
        "sql": "SELECT g.district_name, SUM(sr.expenditure) as total_expenditure, AVG(sr.cost_utilization_percentage) as avg_utilization_pct FROM ap_community360.fact_facility_service_reservoir sr JOIN ap_community360.dim_facility_reservoir res ON sr.service_date IS NOT NULL JOIN ap_community360.dim_facility f ON res.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_geography g ON f.geography_id = g.geography_id WHERE sr.scheme_name = 'Jal Jeevan Mission' AND res.water_quality = 'POTABLE' GROUP BY g.district_name;"
    },

    # ── DEGREE 3 (ORDER 3 JOINS) ───────────────────────────────────────────────
    {
        "degree": "3",
        "tables": "ap_community360.dim_facility_school, ap_community360.dim_facility, ap_community360.dim_geography",
        "question": "How many government schools have functional drinking water and electricity, grouped by district name?",
        "sql": "SELECT g.district_name, COUNT(sch.canonical_facility_id) as schools_with_amenities FROM ap_community360.dim_facility_school sch JOIN ap_community360.dim_facility f ON sch.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_geography g ON f.geography_id = g.geography_id WHERE sch.school_management = 'GOVERNMENT' AND sch.has_drinking_water = True AND sch.has_electricity = True GROUP BY g.district_name;"
    },
    {
        "degree": "3",
        "tables": "ap_community360.dim_facility_hospital, ap_community360.dim_facility, ap_community360.dim_geography",
        "question": "What is the total number of ICU and maternity beds available across all area hospitals, grouped by district name?",
        "sql": "SELECT g.district_name, SUM(h.icu_beds) as total_icu_beds, SUM(h.maternity_beds) as total_maternity_beds FROM ap_community360.dim_facility_hospital h JOIN ap_community360.dim_facility f ON h.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_geography g ON f.geography_id = g.geography_id WHERE h.facility_level = 'AREA_HOSPITAL' GROUP BY g.district_name;"
    },
    {
        "degree": "3",
        "tables": "ap_community360.dim_facility_anganwadi, ap_community360.dim_facility, ap_community360.dim_geography",
        "question": "Count the number of registered pregnant women and preschool children in Anganwadis, grouped by mandal name.",
        "sql": "SELECT g.mandal_name, SUM(awc.registered_pregnant_women) as pregnant_women, SUM(awc.registered_children) as children FROM ap_community360.dim_facility_anganwadi awc JOIN ap_community360.dim_facility f ON awc.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_geography g ON f.geography_id = g.geography_id WHERE f.operational_status = 'OPERATIONAL' GROUP BY g.mandal_name;"
    },
    {
        "degree": "3",
        "tables": "ap_community360.dim_facility_park, ap_community360.dim_facility, ap_community360.dim_geography",
        "question": "Find the total acreage of urban parks that have walking tracks and open gyms, grouped by urban local body (ULB) name.",
        "sql": "SELECT g.ulb_name, SUM(p.area_acres) as total_park_acres FROM ap_community360.dim_facility_park p JOIN ap_community360.dim_facility f ON p.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_geography g ON f.geography_id = g.geography_id WHERE p.has_walking_track = True AND p.has_open_gym = True GROUP BY g.ulb_name;"
    },
    {
        "degree": "3",
        "tables": "ap_community360.dim_facility_community_center, ap_community360.dim_facility, ap_community360.dim_geography",
        "question": "How many air-conditioned community centers with seating capacity over 500 exist in each district?",
        "sql": "SELECT g.district_name, COUNT(cc.canonical_facility_id) as large_ac_centers FROM ap_community360.dim_facility_community_center cc JOIN ap_community360.dim_facility f ON cc.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_geography g ON f.geography_id = g.geography_id WHERE cc.has_ac = True AND cc.seating_capacity >= 500 GROUP BY g.district_name;"
    },
    {
        "degree": "3",
        "tables": "ap_community360.dim_facility_worship, ap_community360.dim_facility, ap_community360.dim_geography",
        "question": "Count the number of major temples under the Endowments department that have online entry pass enabled, grouped by district.",
        "sql": "SELECT g.district_name, COUNT(w.canonical_facility_id) as pass_enabled_temples FROM ap_community360.dim_facility_worship w JOIN ap_community360.dim_facility f ON w.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_geography g ON w.geography_id = g.geography_id WHERE w.under_endowments = 'YES' AND w.entry_pass_enabled = 'YES' GROUP BY g.district_name;"
    },
    {
        "degree": "3",
        "tables": "ap_community360.dim_facility_reservoir, ap_community360.dim_facility, ap_community360.dim_geography",
        "question": "What is the total safe water capacity in litres per day (safe_lpd) provided by functional overhead tanks, grouped by mandal?",
        "sql": "SELECT g.mandal_name, SUM(res.safe_lpd) as total_safe_lpd FROM ap_community360.dim_facility_reservoir res JOIN ap_community360.dim_facility f ON res.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_geography g ON f.geography_id = g.geography_id WHERE res.source_type_name = 'OVERHEAD_TANK' AND res.source_status = 'FUNCTIONAL' GROUP BY g.mandal_name;"
    },
    {
        "degree": "3",
        "tables": "ap_community360.dim_facility_community_hostel, ap_community360.dim_facility, ap_community360.dim_geography",
        "question": "Calculate the total sanctioned capacity and functional toilet count in government-owned BC welfare hostels, grouped by district.",
        "sql": "SELECT g.district_name, SUM(h.sanctioned_capacity) as total_capacity, SUM(h.functional_toilet_count) as total_toilets FROM ap_community360.dim_facility_community_hostel h JOIN ap_community360.dim_facility f ON h.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_geography g ON f.geography_id = g.geography_id WHERE h.hostel_type = 'BC_WELFARE' AND h.building_ownership_type = 'GOVT_OWNED' GROUP BY g.district_name;"
    },
    {
        "degree": "3",
        "tables": "ap_community360.fact_facility_service_rbk, ap_community360.dim_facility, ap_community360.dim_geography",
        "question": "What is the total number of distinct farmers served by RBKs in Anandapuram mandal during 2026?",
        "sql": "SELECT f.facility_name, SUM(r.beneficiaries_served) as total_farmers FROM ap_community360.fact_facility_service_rbk r JOIN ap_community360.dim_facility f ON r.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_geography g ON r.geography_id = g.geography_id WHERE g.mandal_name = 'Anandapuram' GROUP BY f.facility_name;"
    },
    {
        "degree": "3",
        "tables": "ap_community360.dim_facility_blood_bank, ap_community360.dim_facility, ap_community360.dim_geography",
        "question": "List all blood banks that possess apheresis facilities and component separation, showing facility name and district.",
        "sql": "SELECT f.facility_name, g.district_name, bb.blood_bank_type, bb.storage_capacity_units FROM ap_community360.dim_facility_blood_bank bb JOIN ap_community360.dim_facility f ON bb.canonical_facility_id = f.canonical_facility_id JOIN ap_community360.dim_geography g ON f.geography_id = g.geography_id WHERE bb.apheresis_available = True AND bb.component_separation_available = True;"
    },

    # ── DEGREE 2 (ORDER 2 JOINS) ───────────────────────────────────────────────
    {
        "degree": "2",
        "tables": "ap_community360.dim_facility, ap_community360.dim_facility_school",
        "question": "What is the average student-teacher ratio in government schools having computer labs?",
        "sql": "SELECT sch.medium_of_instruction, AVG(sch.student_teacher_ratio) as avg_str FROM ap_community360.dim_facility_school sch JOIN ap_community360.dim_facility f ON sch.canonical_facility_id = f.canonical_facility_id WHERE sch.school_management = 'GOVERNMENT' AND sch.has_computer_lab = True GROUP BY sch.medium_of_instruction;"
    },
    {
        "degree": "2",
        "tables": "ap_community360.dim_facility, ap_community360.dim_facility_hospital",
        "question": "Find the count of doctors and nurses stationed at 24x7 public hospitals, grouped by facility name.",
        "sql": "SELECT f.facility_name, h.doctors_count, h.nurses_count FROM ap_community360.dim_facility_hospital h JOIN ap_community360.dim_facility f ON h.canonical_facility_id = f.canonical_facility_id WHERE h.ownership = 'GOVERNMENT' AND h.is_24x7 = True;"
    },
    {
        "degree": "2",
        "tables": "ap_community360.dim_facility, ap_community360.dim_facility_phc",
        "question": "How many operational PHCs provide ambulance and emergency care services?",
        "sql": "SELECT COUNT(phc.canonical_facility_id) as emergency_phc_count FROM ap_community360.dim_facility_phc phc JOIN ap_community360.dim_facility f ON phc.canonical_facility_id = f.canonical_facility_id WHERE phc.ambulance_available = 'YES' AND phc.emergency_services_available = 'YES' AND f.operational_status = 'OPERATIONAL';"
    },
    {
        "degree": "2",
        "tables": "ap_community360.dim_facility, ap_community360.dim_facility_fps",
        "question": "Count the number of active Fair Price Shops equipped with biometric authentication, grouped by ownership type.",
        "sql": "SELECT fps.ownership, COUNT(fps.canonical_facility_id) as active_fps_count FROM ap_community360.dim_facility_fps fps JOIN ap_community360.dim_facility f ON fps.canonical_facility_id = f.canonical_facility_id WHERE fps.biometric_authentication_available = True AND fps.fps_status = 'ACTIVE' GROUP BY fps.ownership;"
    },
    {
        "degree": "2",
        "tables": "ap_community360.dim_facility, ap_community360.dim_facility_type",
        "question": "List the count of facilities grouped by facility category and planning norm radius in km.",
        "sql": "SELECT t.type_category, t.service_norm_radius_km, COUNT(f.canonical_facility_id) as facility_count FROM ap_community360.dim_facility f JOIN ap_community360.dim_facility_type t ON f.facility_type_id = t.facility_type_id GROUP BY t.type_category, t.service_norm_radius_km;"
    },
    {
        "degree": "2",
        "tables": "ap_community360.dim_facility, ap_community360.dim_geography",
        "question": "What is the count of operational facilities in each district?",
        "sql": "SELECT g.district_name, COUNT(f.canonical_facility_id) as operational_facility_count FROM ap_community360.dim_facility f JOIN ap_community360.dim_geography g ON f.geography_id = g.geography_id WHERE f.operational_status = 'OPERATIONAL' GROUP BY g.district_name;"
    },
    {
        "degree": "2",
        "tables": "ap_community360.fact_facility_service_fps, ap_citizen360.dim_person",
        "question": "Calculate total subsidy amount disbursed at Fair Price Shops to female beneficiaries.",
        "sql": "SELECT SUM(s.subsidy_amount) as total_female_subsidy FROM ap_community360.fact_facility_service_fps s JOIN ap_citizen360.dim_person p ON s.beneficiary_id = p.person_id WHERE p.gender = 'Female';"
    },
    {
        "degree": "2",
        "tables": "ap_community360.fact_facility_access_fps, ap_citizen360.dim_household",
        "question": "Find the average distance in km from households with pink ration cards to their nearest Fair Price Shop.",
        "sql": "SELECT AVG(fa.distance_km) as avg_pink_card_distance FROM ap_community360.fact_facility_access_fps fa JOIN ap_citizen360.dim_household h ON fa.household_id = h.household_id WHERE h.ration_card_type = 'Non-White' AND fa.is_nearest_of_type = True;"
    },
    {
        "degree": "2",
        "tables": "ap_community360.dim_geography, ap_citizen360.dim_district",
        "question": "Compare total registered citizen population from geography spine grouped by district name.",
        "sql": "SELECT d.district_name, SUM(g.population) as total_geography_pop FROM ap_community360.dim_geography g JOIN ap_citizen360.dim_district d ON g.district_name = d.district_name GROUP BY d.district_name;"
    },
    {
        "degree": "2",
        "tables": "ap_community360.dim_facility_electricity_epdcl, ap_community360.dim_facility",
        "question": "List town feeders that have SCADA and smart metering enabled along with their official facility name.",
        "sql": "SELECT f.facility_name, e.feeder_name, e.circle_name FROM ap_community360.dim_facility_electricity_epdcl e JOIN ap_community360.dim_facility f ON e.canonical_facility_id = f.canonical_facility_id WHERE e.is_town_feeder = True AND e.is_scada_enabled = True AND e.is_smart_meter_integrated = True;"
    },

    # ── DEGREE 1 (SINGLE TABLE QUERIES) ─────────────────────────────────────────
    {
        "degree": "1",
        "tables": "ap_community360.dim_facility",
        "question": "How many total facilities are registered in each operational status?",
        "sql": "SELECT operational_status, COUNT(canonical_facility_id) as facility_count FROM ap_community360.dim_facility GROUP BY operational_status;"
    },
    {
        "degree": "1",
        "tables": "ap_community360.dim_facility_school",
        "question": "What is the total number of enrolled students across secondary schools with English medium instruction?",
        "sql": "SELECT SUM(total_students) as total_english_students FROM ap_community360.dim_facility_school WHERE school_category = 'SECONDARY' AND medium_of_instruction = 'ENGLISH';"
    },
    {
        "degree": "1",
        "tables": "ap_community360.dim_facility_hospital",
        "question": "Count the number of Aarogyasri empaneled hospitals grouped by facility level.",
        "sql": "SELECT facility_level, COUNT(canonical_facility_id) as hospital_count FROM ap_community360.dim_facility_hospital WHERE is_aarogyasri_empanelled = True GROUP BY facility_level;"
    },
    {
        "degree": "1",
        "tables": "ap_community360.dim_facility_anganwadi",
        "question": "What is the total count of registered lactating mothers and pregnant women across all Anganwadi centres?",
        "sql": "SELECT SUM(registered_pregnant_women) as total_pregnant_women, SUM(registered_lactating_mothers) as total_lactating_mothers FROM ap_community360.dim_facility_anganwadi;"
    },
    {
        "degree": "1",
        "tables": "ap_community360.dim_facility_fps",
        "question": "How many Fair Price Shops have electronic PoS machines and mobile distribution capability?",
        "sql": "SELECT COUNT(canonical_facility_id) as mobile_epos_fps_count FROM ap_community360.dim_facility_fps WHERE electronic_pos_available = True AND mobile_fps_indicator = True;"
    },
    {
        "degree": "1",
        "tables": "ap_community360.dim_facility_blood_bank",
        "question": "List all blood banks that operate 24x7 and have apheresis equipment available.",
        "sql": "SELECT blood_bank_id, blood_bank_type, storage_capacity_units FROM ap_community360.dim_facility_blood_bank WHERE operating_24x7_indicator = True AND apheresis_available = True;"
    },
    {
        "degree": "1",
        "tables": "ap_community360.dim_facility_reservoir",
        "question": "Calculate the total safe drinking water litres per day (safe_lpd) from functional water sources.",
        "sql": "SELECT source_type_name, SUM(safe_lpd) as total_safe_litres FROM ap_community360.dim_facility_reservoir WHERE source_status = 'FUNCTIONAL' GROUP BY source_type_name;"
    },
    {
        "degree": "1",
        "tables": "ap_community360.dim_facility_park",
        "question": "What is the total acreage of public parks maintained by municipal corporations?",
        "sql": "SELECT SUM(area_acres) as total_acres FROM ap_community360.dim_facility_park WHERE maintained_by LIKE '%MC%' OR maintained_by LIKE '%Municipal%';"
    },
    {
        "degree": "1",
        "tables": "ap_community360.dim_facility_community_center",
        "question": "Find the average seating capacity and rental rate per day for community halls.",
        "sql": "SELECT AVG(seating_capacity) as avg_capacity, AVG(rental_rate_per_day) as avg_rent FROM ap_community360.dim_facility_community_center WHERE center_type = 'COMMUNITY_HALL';"
    },
    {
        "degree": "1",
        "tables": "ap_community360.dim_facility_worship",
        "question": "Count the number of temples classified as 6A under the Endowments Department.",
        "sql": "SELECT COUNT(canonical_facility_id) as class_6a_temple_count FROM ap_community360.dim_facility_worship WHERE temple_classification = '6A' AND under_endowments = 'YES';"
    }
]

# Read existing lines from new_fewshots.jsonl
with open("new_fewshots.jsonl", "r", encoding="utf-8") as f:
    existing_lines = [json.loads(line.strip()) for line in f if line.strip()]

start_id = len(existing_lines) + 1
print(f"Existing fewshots: {len(existing_lines)}. Next ID start: {start_id}")

added = []
for idx, fs in enumerate(fewshots_to_add):
    curr_id = f"{start_id + idx:03d}"
    entry = {
        "id": curr_id,
        "degree": fs["degree"],
        "tables": fs["tables"],
        "question": fs["question"],
        "sql": fs["sql"]
    }
    added.append(entry)

all_fewshots = existing_lines + added

# Write back to new_fewshots.jsonl, new_fewshots.json, and fewshots/new_fewshots.json
for target_path in ["new_fewshots.jsonl", "new_fewshots.json", "fewshots/new_fewshots.json"]:
    with open(target_path, "w", encoding="utf-8") as out:
        for item in all_fewshots:
            out.write(json.dumps(item) + "\n")
    print(f"Updated {target_path} -> {len(all_fewshots)} total records")


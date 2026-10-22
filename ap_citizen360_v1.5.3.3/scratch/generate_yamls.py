import os
import yaml
from pathlib import Path

DEST_DIR = Path("schema/curated_datamodels/tables/community360")
DEST_DIR.mkdir(parents=True, exist_ok=True)

# Table specifications
tables = {
    "dim_facility_type": {
        "description": "Reference taxonomy of community facility types governing classification, ownership, service norms, and owning departments.",
        "primary_key": ["facility_type_id"],
        "columns": [
            ("facility_type_id", "INT", "PK — surrogate type key", [1, 2, 3]),
            ("type_code", "STRING", "Short code: SCHOOL, HOSPITAL, PARK, SHOP, WORSHIP, GOVT_OFFICE, AWC, PHC, RBK", ["SCHOOL", "HOSPITAL", "PHC"]),
            ("type_name", "STRING", "Human-readable facility type name", ["Primary Health Centre", "Government School", "Anganwadi Centre"]),
            ("type_category", "STRING", "Category: EDUCATION, HEALTH, RECREATION, COMMERCE, RELIGIOUS, ADMIN, WELFARE", ["HEALTH", "EDUCATION", "WELFARE"]),
            ("sector", "STRING", "PUBLIC / PRIVATE / MIXED", ["PUBLIC", "PRIVATE"]),
            ("parent_type_id", "INT", "FK self -> dim_facility_type (hierarchy), NULL if top level", [None, 1, 2]),
            ("subtype_table", "STRING", "Name of the 1:1 subtype dimension holding specific attributes", ["dim_facility_school", "dim_facility_hospital"]),
            ("governing_department", "STRING", "Owning department (School Education, HM&FW, MA&UD, Endowments, etc.)", ["HM&FW", "School Education"]),
            ("service_norm_radius_km", "DECIMAL(6,2)", "Planning norm: max distance a citizen should travel to this facility type", [2.0, 5.0, 10.0]),
            ("description", "STRING", "Detailed description of facility type", ["Primary healthcare facility", "State run school"]),
            ("is_active", "BOOLEAN", "Active status flag", [True, False]),
            ("source_system", "STRING", "Source system name", ["AP_PORTAL", "DEPT_REGISTRY"]),
            ("batch_id", "STRING", "Data pipeline batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Timestamp when record was loaded", ["2026-01-01 00:00:00"]),
            ("updated_ts", "TIMESTAMP", "Timestamp when record was last updated", ["2026-01-01 00:00:00"]),
            ("record_status", "STRING", "ACTIVE / RETIRED", ["ACTIVE", "RETIRED"]),
        ],
        "relationships": [
            "ap_community360.dim_facility_type is referenced by ap_community360.dim_facility via facility_type_id.",
            "ap_community360.dim_facility_type parent_type_id references dim_facility_type.facility_type_id.",
            "ap_community360.dim_facility_type is referenced by fact tables via facility_type_id."
        ],
        "business_terms": ["facility_type", "taxonomy", "category", "service_norm", "dimension", "Iceberg"],
        "common_operations": [
            "filter facility types by type_category or governing_department",
            "join dim_facility with dim_facility_type on facility_type_id"
        ]
    },
    "dim_geography": {
        "description": "Conformed geography spine shared between Citizen 360 and Community 360, representing administrative hierarchy from State down to Village and Habitation.",
        "primary_key": ["geography_id"],
        "columns": [
            ("geography_id", "BIGINT", "PK — surrogate SHARED conformed key across Citizen and Community", [101001, 101002]),
            ("geo_level", "STRING", "Administrative level: STATE / DISTRICT / REVENUE_DIVISION / MANDAL / GP_WARD / VILLAGE / HABITATION", ["DISTRICT", "MANDAL", "VILLAGE"]),
            ("state_name", "STRING", "State name", ["Andhra Pradesh"]),
            ("district_name", "STRING", "District name", ["Visakhapatnam", "Krishna", "Guntur"]),
            ("revenue_division", "STRING", "Revenue division name", ["Visakhapatnam", "Vijayawada"]),
            ("mandal_name", "STRING", "Mandal name", ["Anandapuram", "Gajuwaka"]),
            ("gram_panchayat", "STRING", "Gram Panchayat name", ["Anandapuram GP"]),
            ("ward_name", "STRING", "Urban ward name if applicable", ["Ward 12"]),
            ("village_habitation", "STRING", "Village or habitation name", ["Gambheeram"]),
            ("ulb_name", "STRING", "Urban local body name if urban", ["GVMC", "VMC"]),
            ("ulb_type", "STRING", "MUNICIPAL_CORPORATION / MUNICIPALITY / NAGAR_PANCHAYAT / GRAM_PANCHAYAT", ["MUNICIPAL_CORPORATION", "GRAM_PANCHAYAT"]),
            ("pincode", "STRING", "Postal pincode", ["530001", "520001"]),
            ("lgd_state_code", "STRING", "LGD state code", ["28"]),
            ("lgd_district_code", "STRING", "LGD district code", ["510"]),
            ("lgd_mandal_code", "STRING", "LGD mandal code", ["4890"]),
            ("lgd_village_code", "STRING", "LGD village code", ["586001"]),
            ("assembly_constituency", "STRING", "Assembly constituency name", ["Bheemili", "Gajuwaka"]),
            ("parliament_constituency", "STRING", "Parliament constituency name", ["Visakhapatnam", "Anakapalli"]),
            ("latitude", "DOUBLE", "Geographic latitude coordinate", [17.6868, 16.5062]),
            ("longitude", "DOUBLE", "Geographic longitude coordinate", [83.2185, 80.6480]),
            ("boundary_wkt", "STRING", "Polygon boundary in WKT format", ["POLYGON((...))"]),
            ("population", "BIGINT", "Census or registered population", [54200, 120500]),
            ("households", "BIGINT", "Count of households in geography", [12500, 28400]),
            ("area_sqkm", "DECIMAL(12,3)", "Geographic area in square kilometers", [45.250, 112.400]),
            ("source_system", "STRING", "Source registry system", ["REVENUE_LGD", "PANCHAYAT_PORTAL"]),
            ("batch_id", "STRING", "Data pipeline batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Record load timestamp", ["2026-01-01 00:00:00"]),
            ("updated_ts", "TIMESTAMP", "Record update timestamp", ["2026-01-01 00:00:00"]),
            ("record_status", "STRING", "ACTIVE / RETIRED", ["ACTIVE"]),
            ("geo_business_key", "STRING", "Natural business key for geography", ["GEO_AP_510_4890"]),
        ],
        "relationships": [
            "ap_community360.dim_geography geography_id bridges Community facilities to ap_citizen360.dim_village, dim_mandal, dim_district.",
            "ap_community360.dim_geography is referenced by dim_facility and all community fact tables via geography_id."
        ],
        "business_terms": ["geography", "district", "mandal", "village", "lgd", "conformed", "bridge", "dimension", "Iceberg"],
        "common_operations": [
            "aggregate community facilities by district_name and mandal_name",
            "bridge citizen residences in ap_citizen360.dim_person with community facilities via geography_id",
            "filter geography by geo_level, ulb_type, or district_name"
        ]
    },
    "dim_facility": {
        "description": "Central conformed supertype spine representing every physical community facility in Andhra Pradesh with canonical persistent ID, category, location, and operational attributes.",
        "primary_key": ["canonical_facility_id"],
        "columns": [
            ("canonical_facility_id", "STRING", "PK — persistent non-reversible surrogate minted once (e.g. FAC-01H...)", ["FAC-00101", "FAC-00102"]),
            ("facility_type_id", "INT", "FK -> dim_facility_type.facility_type_id", [1, 2, 3]),
            ("facility_category", "STRING", "Denormalised category from type: EDUCATION, HEALTH, WELFARE, COMMERCE, RECREATION", ["EDUCATION", "HEALTH"]),
            ("facility_name", "STRING", "Official name of the facility", ["Zilla Parishad High School", "Primary Health Centre Anandapuram"]),
            ("facility_short_name", "STRING", "Abbreviated name", ["ZPHS Anandapuram", "PHC Anandapuram"]),
            ("ownership_type", "STRING", "GOVERNMENT / PRIVATE / AIDED / TRUST / PPP / COMMUNITY", ["GOVERNMENT", "AIDED"]),
            ("managing_authority", "STRING", "Department / ULB / Panchayat / Trust operating the facility", ["School Education Dept", "HM&FW Dept"]),
            ("operational_status", "STRING", "OPERATIONAL / NON_OPERATIONAL / UNDER_CONSTRUCTION / CLOSED", ["OPERATIONAL", "CLOSED"]),
            ("established_date", "DATE", "Date facility was established", ["1985-06-15", "2010-08-20"]),
            ("geography_id", "BIGINT", "FK -> dim_geography.geography_id (location bridge)", [101001, 101002]),
            ("address_line", "STRING", "Street address", ["Main Road, Anandapuram"]),
            ("locality", "STRING", "Locality or landmark", ["Near Bus Stand"]),
            ("pincode", "STRING", "Postal pincode", ["530001", "531163"]),
            ("latitude", "DOUBLE", "GPS latitude coordinate", [17.7231, 17.8921]),
            ("longitude", "DOUBLE", "GPS longitude coordinate", [83.3012, 83.4120]),
            ("geohash", "STRING", "Geohash for proximity joins", ["tg4v5b"]),
            ("h3_index", "STRING", "Uber H3 spatial cell index", ["8860b1341ffffff"]),
            ("boundary_wkt", "STRING", "Footprint polygon as WKT", ["POLYGON((...))"]),
            ("contact_phone", "STRING", "Phone number", ["0891-252525"]),
            ("contact_email", "STRING", "Email address", ["phc.anandapuram@ap.gov.in"]),
            ("website", "STRING", "Official website", ["https://school.ap.gov.in"]),
            ("verification_status", "STRING", "VERIFIED / UNVERIFIED (eKYC parallel for facilities)", ["VERIFIED", "UNVERIFIED"]),
            ("golden_source", "STRING", "Authoritative source that supplied survived record", ["UDISE_PLUS", "HMIS"]),
            ("valid_from", "TIMESTAMP", "SCD2 effective start timestamp", ["2020-01-01 00:00:00"]),
            ("valid_to", "TIMESTAMP", "SCD2 effective end timestamp (NULL if current)", [None]),
            ("is_current", "BOOLEAN", "SCD2 current row flag", [True, False]),
            ("source_system", "STRING", "Source system", ["COMMUNITY_SPINE"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
            ("updated_ts", "TIMESTAMP", "Update timestamp", ["2026-01-01 00:00:00"]),
            ("record_status", "STRING", "ACTIVE / MERGED / QUARANTINED", ["ACTIVE"]),
            ("condition_grade", "STRING", "Facility condition assessment grade (A/B/C/D)", ["A", "B"]),
            ("construction_year", "INT", "Year of construction", [1995, 2012]),
            ("last_inspection_date", "DATE", "Date of most recent inspection", ["2025-11-10"]),
            ("estimated_replacement_cost_inr", "DECIMAL(18,2)", "Estimated replacement/reconstruction cost in INR", [25000000.00]),
        ],
        "relationships": [
            "ap_community360.dim_facility canonical_facility_id is the primary key and 1:1 parent for all dim_facility_<subtype> tables.",
            "ap_community360.dim_facility joins to dim_facility_type via facility_type_id.",
            "ap_community360.dim_facility joins to dim_geography via geography_id.",
            "ap_community360.dim_facility joins to all fact_facility_* tables via canonical_facility_id."
        ],
        "business_terms": ["facility", "spine", "supertype", "canonical_facility_id", "condition", "dimension", "Iceberg"],
        "common_operations": [
            "join dim_facility with subtype tables on canonical_facility_id",
            "join dim_facility with dim_geography on geography_id to group by district and mandal",
            "filter facilities by operational_status, verification_status, or ownership_type"
        ]
    },
    "dim_facility_school": {
        "description": "Subtype dimension (1:1 with dim_facility) containing education-specific attributes aligned with UDISE+ for all schools in Andhra Pradesh.",
        "primary_key": ["canonical_facility_id"],
        "columns": [
            ("canonical_facility_id", "STRING", "PK / FK -> dim_facility (1:1)", ["FAC-SCH-001"]),
            ("udise_plus_code", "STRING", "UDISE+ school code (natural key)", ["28130100101"]),
            ("school_management", "STRING", "GOVERNMENT / AIDED / PRIVATE_UNAIDED / CENTRAL / MODEL / RESIDENTIAL", ["GOVERNMENT", "PRIVATE_UNAIDED"]),
            ("school_category", "STRING", "PRIMARY / UPPER_PRIMARY / SECONDARY / HIGHER_SECONDARY / COMPOSITE", ["SECONDARY", "PRIMARY"]),
            ("lowest_class", "INT", "Lowest class taught (e.g. 1 or 6)", [1, 6]),
            ("highest_class", "INT", "Highest class taught (e.g. 5, 10, 12)", [10, 12]),
            ("board_affiliation", "STRING", "SSC / CBSE / ICSE / STATE_OPEN", ["SSC", "CBSE"]),
            ("medium_of_instruction", "STRING", "TELUGU / ENGLISH / URDU / BILINGUAL", ["ENGLISH", "TELUGU"]),
            ("gender_type", "STRING", "BOYS / GIRLS / CO_ED", ["CO_ED", "GIRLS"]),
            ("total_students", "INT", "Total enrolled students count", [450, 820]),
            ("total_boys", "INT", "Enrolled boys count", [220, 410]),
            ("total_girls", "INT", "Enrolled girls count", [230, 410]),
            ("total_teachers", "INT", "Total active teachers count", [18, 32]),
            ("sanctioned_teachers", "INT", "Sanctioned teacher posts", [20, 35]),
            ("student_teacher_ratio", "DECIMAL(6,2)", "Student to teacher ratio (STR)", [25.0, 23.4]),
            ("total_classrooms", "INT", "Total classrooms count", [15, 25]),
            ("classrooms_good_condition", "INT", "Classrooms in good condition", [12, 22]),
            ("building_status", "STRING", "PUCCA / SEMI_PUCCA / KUTCHA / NO_BUILDING", ["PUCCA"]),
            ("has_electricity", "BOOLEAN", "Electricity available flag", [True, False]),
            ("has_drinking_water", "BOOLEAN", "Drinking water available flag", [True, False]),
            ("has_boys_toilet", "BOOLEAN", "Boys toilet available flag", [True, False]),
            ("has_girls_toilet", "BOOLEAN", "Girls toilet available flag", [True, False]),
            ("has_cwsn_toilet", "BOOLEAN", "Toilet for children with special needs flag", [True, False]),
            ("has_ramp", "BOOLEAN", "Disability ramp available flag", [True, False]),
            ("has_library", "BOOLEAN", "Library available flag", [True, False]),
            ("has_computer_lab", "BOOLEAN", "Computer lab available flag", [True, False]),
            ("has_smart_classroom", "BOOLEAN", "Smart/digital classroom available flag", [True, False]),
            ("has_playground", "BOOLEAN", "Playground available flag", [True, False]),
            ("has_boundary_wall", "BOOLEAN", "Boundary wall available flag", [True, False]),
            ("has_midday_meal", "BOOLEAN", "Midday meal (Jagananna Gorumudha) served flag", [True, False]),
            ("internet_available", "BOOLEAN", "Internet connectivity available flag", [True, False]),
            ("academic_session", "STRING", "Academic session year (e.g. 2025-26)", ["2025-26"]),
            ("source_system", "STRING", "Source system", ["UDISE_PLUS"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
            ("updated_ts", "TIMESTAMP", "Update timestamp", ["2026-01-01 00:00:00"]),
            ("record_status", "STRING", "ACTIVE / RETIRED", ["ACTIVE"]),
        ],
        "relationships": [
            "ap_community360.dim_facility_school canonical_facility_id joins 1:1 to dim_facility.canonical_facility_id.",
            "ap_community360.dim_facility_school relates to ap_citizen360.dim_student via udise_plus_code or school_name.",
            "ap_community360.dim_facility_school joins with dim_facility and dim_geography to analyze education infrastructure by district and mandal."
        ],
        "business_terms": ["school", "education", "udise", "classrooms", "teachers", "students", "str", "dimension", "Iceberg"],
        "common_operations": [
            "join dim_facility_school with dim_facility on canonical_facility_id",
            "join dim_facility_school with ap_citizen360.dim_student to analyze student enrolments and infrastructure",
            "filter schools by medium_of_instruction, has_computer_lab, or student_teacher_ratio"
        ]
    },
    "dim_facility_hospital": {
        "description": "Subtype dimension (1:1 with dim_facility) containing healthcare-specific attributes aligned with HMIS and Aarogyasri empaneled facilities.",
        "primary_key": ["canonical_facility_id"],
        "columns": [
            ("canonical_facility_id", "STRING", "PK / FK -> dim_facility (1:1)", ["FAC-HOS-001"]),
            ("hmis_facility_code", "STRING", "HMIS facility code", ["HMIS-AP-1002"]),
            ("nin", "STRING", "National Identification Number (facility registry)", ["NIN-280012"]),
            ("facility_level", "STRING", "SUB_CENTER / PHC / UPHC / CHC / AREA_HOSPITAL / DISTRICT_HOSPITAL / TEACHING / PRIVATE", ["AREA_HOSPITAL", "DISTRICT_HOSPITAL"]),
            ("ownership", "STRING", "GOVERNMENT / PRIVATE / TRUST / PPP", ["GOVERNMENT", "TRUST"]),
            ("total_beds", "INT", "Total bed capacity", [150, 350]),
            ("icu_beds", "INT", "ICU bed capacity", [12, 30]),
            ("maternity_beds", "INT", "Maternity bed capacity", [30, 60]),
            ("emergency_beds", "INT", "Emergency bed capacity", [10, 25]),
            ("specialties", "STRING", "Supported medical specialties array/text (e.g. GENERAL_MEDICINE, PEDIATRICS, OBG)", ["GENERAL_MEDICINE,PEDIATRICS,OBG"]),
            ("doctors_count", "INT", "Number of doctors", [25, 60]),
            ("nurses_count", "INT", "Number of nurses", [45, 110]),
            ("paramedic_count", "INT", "Paramedic staff count", [15, 30]),
            ("has_pharmacy", "BOOLEAN", "Pharmacy available flag", [True, False]),
            ("has_diagnostic_lab", "BOOLEAN", "Diagnostic lab available flag", [True, False]),
            ("has_blood_bank", "BOOLEAN", "Blood bank available flag", [True, False]),
            ("has_operation_theatre", "BOOLEAN", "Operation theatre available flag", [True, False]),
            ("has_ambulance", "BOOLEAN", "Ambulance facility available flag", [True, False]),
            ("has_emergency_services", "BOOLEAN", "Emergency care available flag", [True, False]),
            ("is_24x7", "BOOLEAN", "Round the clock operation flag", [True, False]),
            ("operating_hours", "STRING", "Operating hours description", ["24 Hours", "8 AM - 8 PM"]),
            ("is_aarogyasri_empanelled", "BOOLEAN", "Dr. YSR Aarogyasri empanelled flag", [True, False]),
            ("aarogyasri_id", "STRING", "Aarogyasri empanelment ID", ["AAR-VSP-001"]),
            ("is_pmjay_empanelled", "BOOLEAN", "Ayushman Bharat PMJAY empanelled flag", [True, False]),
            ("source_system", "STRING", "Source system", ["HMIS", "AAROGYASRI_PORTAL"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
            ("updated_ts", "TIMESTAMP", "Update timestamp", ["2026-01-01 00:00:00"]),
            ("record_status", "STRING", "ACTIVE / RETIRED", ["ACTIVE"]),
        ],
        "relationships": [
            "ap_community360.dim_facility_hospital canonical_facility_id joins 1:1 to dim_facility.canonical_facility_id.",
            "ap_community360.dim_facility_hospital joins with ap_citizen360.dim_health_profile via aarogyasri_id or facility location.",
            "ap_community360.dim_facility_hospital connects to dim_facility_blood_bank via parent_hospital_key."
        ],
        "business_terms": ["hospital", "healthcare", "beds", "icu", "aarogyasri", "hmis", "doctors", "dimension", "Iceberg"],
        "common_operations": [
            "join dim_facility_hospital with dim_facility on canonical_facility_id",
            "filter hospitals by is_aarogyasri_empanelled, total_beds, or has_icu_beds",
            "aggregate bed capacity by district and ownership type"
        ]
    },
    "dim_facility_anganwadi": {
        "description": "Subtype dimension (1:1 with dim_facility) for Anganwadi Centres (AWC) providing integrated child development services (ICDS), preschool, and nutrition.",
        "primary_key": ["canonical_facility_id"],
        "columns": [
            ("facility_id", "BIGINT", "Source internal facility numeric identifier", [80101, 80102]),
            ("canonical_facility_id", "STRING", "PK / FK -> dim_facility (1:1)", ["FAC-AWC-001"]),
            ("awc_code", "STRING", "Anganwadi centre code", ["AWC280101"]),
            ("project_code", "STRING", "ICDS Project code", ["ICDS-01"]),
            ("project_name", "STRING", "ICDS Project name", ["Anandapuram Urban"]),
            ("sector_code", "STRING", "ICDS Sector code", ["SEC-04"]),
            ("sector_name", "STRING", "ICDS Sector name", ["Bheemili Sector"]),
            ("center_type", "STRING", "MAIN / MINI", ["MAIN", "MINI"]),
            ("building_type", "STRING", "GOVT_OWNED / RENTED / COMMUNITY_BUILDING / SCHOOL", ["GOVT_OWNED", "RENTED"]),
            ("total_registered_beneficiaries", "BIGINT", "Total registered children, pregnant and lactating mothers", [85, 120]),
            ("registered_children", "BIGINT", "Registered preschool and infant children", [50, 75]),
            ("registered_pregnant_women", "BIGINT", "Registered pregnant women", [18, 22]),
            ("registered_lactating_mothers", "BIGINT", "Registered lactating mothers", [17, 23]),
            ("worker_present", "STRING", "Anganwadi worker availability (YES/NO)", ["YES", "NO"]),
            ("helper_present", "STRING", "Anganwadi helper availability (YES/NO)", ["YES", "NO"]),
            ("serves_hot_meal", "STRING", "Serves hot cooked meal flag (YES/NO)", ["YES", "NO"]),
            ("has_toilet", "STRING", "Toilet facility available (YES/NO)", ["YES", "NO"]),
            ("has_drinking_water", "STRING", "Drinking water facility available (YES/NO)", ["YES", "NO"]),
            ("has_electricity", "STRING", "Electricity connection available (YES/NO)", ["YES", "NO"]),
            ("has_kitchen", "STRING", "Dedicated kitchen available (YES/NO)", ["YES", "NO"]),
            ("has_preschool_kit", "STRING", "Preschool learning kit available (YES/NO)", ["YES", "NO"]),
            ("has_milk_supply", "STRING", "Milk supply regular (YES/NO)", ["YES", "NO"]),
            ("has_egg_supply", "STRING", "Egg supply regular (YES/NO)", ["YES", "NO"]),
            ("has_supplementary_nutrition", "STRING", "Supplementary nutrition provided (YES/NO)", ["YES", "NO"]),
            ("aww_employee_id", "STRING", "Anganwadi worker employee ID", ["AWW-9812"]),
            ("aww_employee_name", "STRING", "Anganwadi worker name", ["Lakshmi Devi"]),
            ("aww_position", "STRING", "Worker position designation", ["Anganwadi Worker"]),
            ("aww_mobile", "STRING", "Worker contact mobile", ["9876543210"]),
            ("aww_experience", "STRING", "Worker years of experience", ["8 Years"]),
            ("aww_qualification", "STRING", "Worker educational qualification", ["Intermediate", "Graduate"]),
            ("source_system", "STRING", "Source system", ["POSHAN_TRACKER", "WDCW_PORTAL"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
            ("updated_ts", "TIMESTAMP", "Update timestamp", ["2026-01-01 00:00:00"]),
            ("record_status", "STRING", "ACTIVE / RETIRED", ["ACTIVE"]),
        ],
        "relationships": [
            "ap_community360.dim_facility_anganwadi canonical_facility_id joins 1:1 to dim_facility.canonical_facility_id.",
            "ap_community360.dim_facility_anganwadi joins to fact_facility_anganwadi_service via canonical_facility_id.",
            "ap_community360.dim_facility_anganwadi joins to fact_facility_angwanwadi_access via canonical_facility_id."
        ],
        "business_terms": ["anganwadi", "awc", "icds", "poshan", "nutrition", "preschool", "pregnant_women", "dimension", "Iceberg"],
        "common_operations": [
            "join dim_facility_anganwadi with dim_facility on canonical_facility_id",
            "join dim_facility_anganwadi with fact_facility_anganwadi_service on canonical_facility_id",
            "count registered beneficiaries and children by project_name and building_type"
        ]
    },
    "dim_facility_phc": {
        "description": "Subtype dimension (1:1 with dim_facility) for Primary Health Centres (PHC) and Urban Primary Health Centres (UPHC) covering outpatient, delivery, diagnostic, and emergency services.",
        "primary_key": ["canonical_facility_id"],
        "columns": [
            ("canonical_facility_id", "STRING", "PK / FK -> dim_facility (1:1)", ["FAC-PHC-001"]),
            ("phc_code", "STRING", "PHC facility code", ["PHC-280101"]),
            ("phc_type", "STRING", "PHC / UPHC / CHC", ["PHC", "UPHC"]),
            ("ambulance_available", "STRING", "Ambulance availability flag (YES/NO)", ["YES", "NO"]),
            ("pharmacy_available", "STRING", "Pharmacy availability flag (YES/NO)", ["YES", "NO"]),
            ("delivery_services_available", "STRING", "Maternal delivery services available (YES/NO)", ["YES", "NO"]),
            ("emergency_services_available", "STRING", "Emergency services available (YES/NO)", ["YES", "NO"]),
            ("inpatient_services_available", "STRING", "Inpatient bed facility available (YES/NO)", ["YES", "NO"]),
            ("outpatient_services_available", "STRING", "Outpatient doctor consultation available (YES/NO)", ["YES", "NO"]),
            ("has_doctor_facility", "STRING", "Doctor stationed at facility (YES/NO)", ["YES", "NO"]),
            ("has_diagnostic_service", "STRING", "Diagnostic/lab services available (YES/NO)", ["YES", "NO"]),
            ("has_bed_facility", "STRING", "Inpatient beds present (YES/NO)", ["YES", "NO"]),
            ("has_ward_facility", "STRING", "Separate wards available (YES/NO)", ["YES", "NO"]),
            ("has_block_facility", "STRING", "Multiple clinical blocks present (YES/NO)", ["YES", "NO"]),
            ("has_multifloor_facility", "STRING", "Multi-floor building (YES/NO)", ["YES", "NO"]),
            ("operational_status", "STRING", "OPERATIONAL / NON_OPERATIONAL", ["OPERATIONAL"]),
            ("source_system", "STRING", "Source system", ["HMIS_PHC_PORTAL"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
            ("updated_ts", "TIMESTAMP", "Update timestamp", ["2026-01-01 00:00:00"]),
            ("record_status", "STRING", "ACTIVE / RETIRED", ["ACTIVE"]),
        ],
        "relationships": [
            "ap_community360.dim_facility_phc canonical_facility_id joins 1:1 to dim_facility.canonical_facility_id.",
            "ap_community360.dim_facility_phc joins to fact_facility_service_phc via canonical_facility_id.",
            "ap_community360.dim_facility_phc joins to fact_facility_access_phc via canonical_facility_id."
        ],
        "business_terms": ["phc", "uphc", "primary_healthcare", "doctor", "ambulance", "pharmacy", "delivery", "dimension", "Iceberg"],
        "common_operations": [
            "join dim_facility_phc with dim_facility on canonical_facility_id",
            "join dim_facility_phc with fact_facility_service_phc on canonical_facility_id",
            "filter PHCs with delivery_services_available = 'YES' and ambulance_available = 'YES'"
        ]
    },
    "dim_facility_park": {
        "description": "Subtype dimension (1:1 with dim_facility) representing public parks, botanical gardens, and recreational open spaces in urban and rural habitations.",
        "primary_key": ["canonical_facility_id"],
        "columns": [
            ("canonical_facility_id", "STRING", "PK / FK -> dim_facility (1:1)", ["FAC-PRK-001"]),
            ("park_type", "STRING", "NEIGHBORHOOD_PARK / URBAN_PARK / BOTANICAL_GARDEN / PLAYGROUND", ["URBAN_PARK", "NEIGHBORHOOD_PARK"]),
            ("area_acres", "DECIMAL(10,2)", "Park area in acres", [4.50, 12.80]),
            ("maintained_by", "STRING", "ULB / Forest Dept / VMRDA / Panchayat", ["GVMC", "VMRDA"]),
            ("has_walking_track", "BOOLEAN", "Walking track available flag", [True, False]),
            ("has_childrens_play_area", "BOOLEAN", "Children play equipment present flag", [True, False]),
            ("has_open_gym", "BOOLEAN", "Outdoor fitness gym present flag", [True, False]),
            ("has_seating", "BOOLEAN", "Benches/seating present flag", [True, False]),
            ("has_lighting", "BOOLEAN", "Night lighting installed flag", [True, False]),
            ("has_toilets", "BOOLEAN", "Public toilets available flag", [True, False]),
            ("has_drinking_water", "BOOLEAN", "Drinking water RO/tap available flag", [True, False]),
            ("has_parking", "BOOLEAN", "Parking area available flag", [True, False]),
            ("has_water_body", "BOOLEAN", "Pond, lake, or fountain present flag", [True, False]),
            ("tree_count", "INT", "Count of mature trees", [150, 480]),
            ("is_free_entry", "BOOLEAN", "Free public entry flag", [True, False]),
            ("entry_fee", "DECIMAL(8,2)", "Entry fee per person in INR", [0.00, 20.00]),
            ("opening_hours", "STRING", "Timings (e.g. 5:00 AM - 9:00 PM)", ["5:00 AM - 9:00 PM"]),
            ("source_system", "STRING", "Source system", ["MAUD_GREEN_PORTAL"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
            ("updated_ts", "TIMESTAMP", "Update timestamp", ["2026-01-01 00:00:00"]),
            ("record_status", "STRING", "ACTIVE / RETIRED", ["ACTIVE"]),
        ],
        "relationships": [
            "ap_community360.dim_facility_park canonical_facility_id joins 1:1 to dim_facility.canonical_facility_id.",
            "ap_community360.dim_facility_park joins with dim_facility and dim_geography to calculate recreational green cover."
        ],
        "business_terms": ["park", "recreation", "greenery", "open_gym", "walking_track", "dimension", "Iceberg"],
        "common_operations": [
            "join dim_facility_park with dim_facility on canonical_facility_id",
            "calculate total green park area in acres grouped by district or mandal",
            "find parks with has_open_gym = True and is_free_entry = True"
        ]
    },
    "dim_facility_community_center": {
        "description": "Subtype dimension (1:1 with dim_facility) for community halls, kalyana mandapams, and village public meeting venues.",
        "primary_key": ["canonical_facility_id"],
        "columns": [
            ("canonical_facility_id", "STRING", "PK / FK -> dim_facility (1:1)", ["FAC-CC-001"]),
            ("center_type", "STRING", "COMMUNITY_HALL / KALYANA_MANDAPAM / YOUTH_CENTER / VILLAGE_CHAVADI", ["COMMUNITY_HALL", "KALYANA_MANDAPAM"]),
            ("managing_authority", "STRING", "Gram Panchayat / Municipal Corporation / Trust", ["Gram Panchayat", "GVMC"]),
            ("seating_capacity", "INT", "Auditorium seating capacity", [250, 600]),
            ("hall_area_sqft", "DECIMAL(10,2)", "Total indoor hall area in square feet", [3500.00, 7500.00]),
            ("has_stage", "BOOLEAN", "Stage/dais present flag", [True, False]),
            ("has_kitchen", "BOOLEAN", "Community cooking kitchen present flag", [True, False]),
            ("has_ac", "BOOLEAN", "Air conditioning present flag", [True, False]),
            ("has_power_backup", "BOOLEAN", "Generator/inverter backup available flag", [True, False]),
            ("has_parking", "BOOLEAN", "Vehicle parking available flag", [True, False]),
            ("has_toilets", "BOOLEAN", "Restroom facility present flag", [True, False]),
            ("is_disabled_friendly", "BOOLEAN", "Wheelchair ramp and accessible restrooms present flag", [True, False]),
            ("amenities", "STRING", "Array/comma-separated list of amenities", ["STAGE,KITCHEN,POWER_BACKUP"]),
            ("rental_available", "BOOLEAN", "Public reservation and renting allowed flag", [True, False]),
            ("rental_rate_per_day", "DECIMAL(10,2)", "Daily rental rate in INR", [5000.00, 15000.00]),
            ("source_system", "STRING", "Source system", ["PRRD_ASSET_REGISTRY"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
            ("updated_ts", "TIMESTAMP", "Update timestamp", ["2026-01-01 00:00:00"]),
            ("record_status", "STRING", "ACTIVE / RETIRED", ["ACTIVE"]),
        ],
        "relationships": [
            "ap_community360.dim_facility_community_center canonical_facility_id joins 1:1 to dim_facility.canonical_facility_id.",
            "ap_community360.dim_facility_community_center joins with dim_facility and dim_geography to evaluate public meeting infrastructure."
        ],
        "business_terms": ["community_center", "kalyana_mandapam", "seating_capacity", "hall", "rental", "dimension", "Iceberg"],
        "common_operations": [
            "join dim_facility_community_center with dim_facility on canonical_facility_id",
            "filter community centers by seating_capacity >= 500 and has_ac = True",
            "aggregate available halls by managing_authority"
        ]
    },
    "dim_facility_fps": {
        "description": "Subtype dimension (1:1 with dim_facility) representing Fair Price Shops (Ration Shops) distributing PDS commodities across Andhra Pradesh.",
        "primary_key": ["canonical_facility_id"],
        "columns": [
            ("canonical_facility_id", "STRING", "PK / FK -> dim_facility (1:1)", ["FAC-FPS-001"]),
            ("fps_id", "BIGINT", "Natural FPS numeric ID", [108001, 108002]),
            ("shop_no", "STRING", "PDS Fair Price Shop registration number", ["FPS-VSP-101"]),
            ("shop_type", "STRING", "REGULAR / MOBILE_FPS / TEMPORARY", ["REGULAR", "MOBILE_FPS"]),
            ("fps_type", "STRING", "FPS classification type", ["RURAL_FPS", "URBAN_FPS"]),
            ("trade_license_no", "STRING", "Civil supplies trade license number", ["LIC-2024-881"]),
            ("owner_name", "STRING", "FPS dealer or operating group name", ["K. Venkata Rao"]),
            ("ownership", "STRING", "INDIVIDUAL / SHG / PACS / GCC", ["SHG", "INDIVIDUAL"]),
            ("depot_id", "STRING", "Associated MLS / Civil Supplies depot code", ["MLS-VSP-01"]),
            ("reservation_category", "STRING", "Dealer reservation category (OPEN / BC / SC / ST / WOMEN)", ["WOMEN_SHG", "OPEN"]),
            ("license_valid_from", "DATE", "License validity start date", ["2022-04-01"]),
            ("license_valid_upto", "DATE", "License expiration date", ["2027-03-31"]),
            ("operating_since", "DATE", "Date FPS started operating", ["2015-06-01"]),
            ("fps_status", "STRING", "ACTIVE / SUSPENDED / CANCELLED", ["ACTIVE"]),
            ("is_registered", "BOOLEAN", "Registered in civil supplies portal flag", [True, False]),
            ("is_license_active", "BOOLEAN", "License currently valid flag", [True, False]),
            ("is_operational", "BOOLEAN", "Shop open and functioning flag", [True, False]),
            ("electronic_pos_available", "BOOLEAN", "e-PoS device available flag", [True, False]),
            ("biometric_authentication_available", "BOOLEAN", "Aadhaar biometric scanner functional flag", [True, False]),
            ("mobile_fps_indicator", "BOOLEAN", "Mobile dispensing vehicle (MDV) flag", [True, False]),
            ("source_system", "STRING", "Source system", ["EPOS_AP_CIVIL_SUPPLIES"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
            ("updated_ts", "TIMESTAMP", "Update timestamp", ["2026-01-01 00:00:00"]),
            ("record_status", "STRING", "ACTIVE / RETIRED", ["ACTIVE"]),
        ],
        "relationships": [
            "ap_community360.dim_facility_fps canonical_facility_id joins 1:1 to dim_facility.canonical_facility_id.",
            "ap_community360.dim_facility_fps connects to fact_facility_service_fps via canonical_facility_id.",
            "ap_community360.dim_facility_fps connects to fact_facility_access_fps via canonical_facility_id.",
            "ap_community360.dim_facility_fps connects to ap_citizen360.dim_household via ration distribution."
        ],
        "business_terms": ["fps", "fair_price_shop", "ration_shop", "pds", "epos", "civil_supplies", "dealer", "dimension", "Iceberg"],
        "common_operations": [
            "join dim_facility_fps with dim_facility on canonical_facility_id",
            "join dim_facility_fps with fact_facility_service_fps on canonical_facility_id",
            "filter operational FPS with electronic_pos_available = True"
        ]
    },
    "dim_facility_blood_bank": {
        "description": "Subtype dimension (1:1 with dim_facility) for blood banks and component separation facilities providing life-saving blood supply across Andhra Pradesh.",
        "primary_key": ["canonical_facility_id"],
        "columns": [
            ("canonical_facility_id", "STRING", "PK / FK -> dim_facility (1:1)", ["FAC-BLD-001"]),
            ("blood_bank_id", "STRING", "Blood Bank natural identifier", ["BB-AP-010"]),
            ("blood_bank_license_number", "STRING", "Drug Control Administration license number", ["LIC-BB-28-091"]),
            ("blood_bank_type", "STRING", "GOVT_HOSPITAL / RED_CROSS / TRUST / PRIVATE_HOSPITAL", ["GOVT_HOSPITAL", "RED_CROSS"]),
            ("parent_hospital_key", "STRING", "Associated hospital canonical_facility_id if hospital-based", ["FAC-HOS-001"]),
            ("storage_capacity_units", "DECIMAL(12,2)", "Total blood storage unit capacity", [500.00, 1200.00]),
            ("component_separation_available", "BOOLEAN", "Component separation facility present flag", [True, False]),
            ("blood_component_types", "STRING", "Supported blood components (PRBC, FFP, PLATELETS, CRYOPRECIPITATE)", ["PRBC,FFP,PLATELETS"]),
            ("cold_storage_available", "BOOLEAN", "Deep freezer/cold storage available flag", [True, False]),
            ("cold_storage_capacity_units", "DECIMAL(12,2)", "Cold storage capacity in units", [800.00, 2000.00]),
            ("testing_lab_available", "BOOLEAN", "Testing laboratory available flag", [True, False]),
            ("mobile_collection_unit_available", "BOOLEAN", "Mobile blood donation van available flag", [True, False]),
            ("apheresis_available", "BOOLEAN", "Plateletpheresis/Apheresis machine available flag", [True, False]),
            ("accreditation_code", "STRING", "NABH accreditation code", ["NABH-BB-2024"]),
            ("emergency_service_available", "BOOLEAN", "24/7 Emergency blood issue available flag", [True, False]),
            ("operating_24x7_indicator", "BOOLEAN", "24x7 continuous operation flag", [True, False]),
            ("source_system", "STRING", "Source system", ["E_RAKTAKOSH_AP"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
            ("updated_ts", "TIMESTAMP", "Update timestamp", ["2026-01-01 00:00:00"]),
            ("record_status", "STRING", "ACTIVE / RETIRED", ["ACTIVE"]),
        ],
        "relationships": [
            "ap_community360.dim_facility_blood_bank canonical_facility_id joins 1:1 to dim_facility.canonical_facility_id.",
            "ap_community360.dim_facility_blood_bank parent_hospital_key relates to dim_facility_hospital.canonical_facility_id.",
            "ap_community360.dim_facility_blood_bank connects to fact_facility_access_blood_bank via canonical_facility_id."
        ],
        "business_terms": ["blood_bank", "apheresis", "components", "e_raktakosh", "platelets", "storage_capacity", "dimension", "Iceberg"],
        "common_operations": [
            "join dim_facility_blood_bank with dim_facility on canonical_facility_id",
            "find blood banks with apheresis_available = True and component_separation_available = True",
            "aggregate total blood storage capacity by district"
        ]
    },
    "dim_facility_community_hostel": {
        "description": "Subtype dimension (1:1 with dim_facility) for welfare hostels (SC/ST/BC/Minority/Social Welfare) housing students across Andhra Pradesh.",
        "primary_key": ["canonical_facility_id"],
        "columns": [
            ("canonical_facility_id", "STRING", "PK / FK -> dim_facility (1:1)", ["FAC-HST-001"]),
            ("hostel_code", "STRING", "Departmental hostel natural code", ["HST-SC-101"]),
            ("hostel_name", "STRING", "Full hostel name", ["Dr. B.R. Ambedkar Post-Matric Boys Hostel"]),
            ("hostel_category", "STRING", "PRE_MATRIC / POST_MATRIC / COLLEGE_HOSTEL", ["POST_MATRIC", "PRE_MATRIC"]),
            ("hostel_type", "STRING", "SC_WELFARE / ST_WELFARE / BC_WELFARE / SOCIAL_WELFARE / MINORITY", ["SC_WELFARE", "BC_WELFARE"]),
            ("gender_category", "STRING", "BOYS / GIRLS", ["BOYS", "GIRLS"]),
            ("managing_department", "STRING", "Social Welfare / Tribal Welfare / BC Welfare Dept", ["Social Welfare Dept"]),
            ("sanctioned_capacity", "INT", "Sanctioned student intake capacity", [100, 200]),
            ("building_ownership_type", "STRING", "GOVT_OWNED / RENTED", ["GOVT_OWNED", "RENTED"]),
            ("room_count", "INT", "Count of living dormitories/rooms", [12, 24]),
            ("bed_count", "INT", "Count of available beds", [100, 195]),
            ("dining_hall_available", "BOOLEAN", "Mess/dining hall available flag", [True, False]),
            ("kitchen_available", "BOOLEAN", "Cooking kitchen available flag", [True, False]),
            ("drinking_water_available", "BOOLEAN", "Purified RO drinking water flag", [True, False]),
            ("functional_toilet_count", "INT", "Count of working toilets", [10, 16]),
            ("electricity_available", "BOOLEAN", "Electricity available flag", [True, False]),
            ("security_available", "BOOLEAN", "Security personnel posted flag", [True, False]),
            ("warden_quarter_available", "BOOLEAN", "Residential warden quarter available flag", [True, False]),
            ("nearest_school_or_college_key", "STRING", "Mapped school or college facility ID", ["FAC-SCH-001"]),
            ("source_system", "STRING", "Source system", ["JNIK_WELFARE_PORTAL"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
            ("updated_ts", "TIMESTAMP", "Update timestamp", ["2026-01-01 00:00:00"]),
            ("record_status", "STRING", "ACTIVE / RETIRED", ["ACTIVE"]),
        ],
        "relationships": [
            "ap_community360.dim_facility_community_hostel canonical_facility_id joins 1:1 to dim_facility.canonical_facility_id.",
            "ap_community360.dim_facility_community_hostel nearest_school_or_college_key relates to dim_facility_school.canonical_facility_id.",
            "ap_community360.dim_facility_community_hostel connects to ap_citizen360.dim_student who reside in welfare hostels."
        ],
        "business_terms": ["hostel", "welfare", "sc_welfare", "bc_welfare", "capacity", "dormitory", "dimension", "Iceberg"],
        "common_operations": [
            "join dim_facility_community_hostel with dim_facility on canonical_facility_id",
            "aggregate hostel sanctioned_capacity and bed_count by hostel_type and district",
            "join dim_facility_community_hostel with ap_citizen360.dim_student to analyze resident students"
        ]
    },
    "dim_facility_worship": {
        "description": "Subtype dimension (1:1 with dim_facility) representing temples, mosques, churches, and pilgrimage places managed under the Endowments department or registered trusts.",
        "primary_key": ["canonical_facility_id"],
        "columns": [
            ("canonical_facility_id", "STRING", "PK / FK -> dim_facility (1:1)", ["FAC-WOR-001"]),
            ("temple_id", "BIGINT", "Endowments department temple natural identifier", [50101, 50102]),
            ("geography_id", "BIGINT", "FK -> dim_geography.geography_id", [101001, 101002]),
            ("religion", "STRING", "HINDU / MUSLIM / CHRISTIAN / JAIN / BUDDHIST / SIKH", ["HINDU", "MUSLIM", "CHRISTIAN"]),
            ("worship_place_type", "STRING", "TEMPLE / MOSQUE / CHURCH / GURDWARA / SHRINE", ["TEMPLE", "CHURCH"]),
            ("temple_classification", "STRING", "MAJOR_TEMPLE / 6A / 6B / 6C / REGIONAL / LOCAL", ["6A", "MAJOR_TEMPLE"]),
            ("managing_trust", "STRING", "Trust / Board name (e.g. TTD, Simhachalam Devasthanam)", ["Endowments Trust Board"]),
            ("under_endowments", "STRING", "Under Endowments Department control (YES/NO)", ["YES", "NO"]),
            ("entry_pass_enabled", "STRING", "Online darshan/ticket pass enabled (YES/NO)", ["YES", "NO"]),
            ("protocol_officer_name", "STRING", "Executive/protocol officer name", ["R. Krishna Murthy"]),
            ("protocol_officer_mobile", "STRING", "Officer mobile contact", ["9848012345"]),
            ("source_system", "STRING", "Source system", ["ENDOWMENTS_DWH_AP"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
            ("updated_ts", "TIMESTAMP", "Update timestamp", ["2026-01-01 00:00:00"]),
            ("record_status", "STRING", "ACTIVE / RETIRED", ["ACTIVE"]),
        ],
        "relationships": [
            "ap_community360.dim_facility_worship canonical_facility_id joins 1:1 to dim_facility.canonical_facility_id.",
            "ap_community360.dim_facility_worship joins to dim_geography via geography_id."
        ],
        "business_terms": ["worship", "temple", "endowments", "religion", "darshan", "trust", "dimension", "Iceberg"],
        "common_operations": [
            "join dim_facility_worship with dim_facility on canonical_facility_id",
            "filter temples by temple_classification and under_endowments = 'YES'",
            "count worship places by religion and district"
        ]
    },
    "dim_facility_reservoir": {
        "description": "Subtype dimension (1:1 with dim_facility) representing drinking water reservoirs, surface water sources, overhead tanks, and piped water supply infrastructure.",
        "primary_key": ["canonical_facility_id"],
        "columns": [
            ("canonical_facility_id", "STRING", "PK / FK -> dim_facility (1:1)", ["FAC-RES-001"]),
            ("reservoir_code", "STRING", "Natural reservoir or water source code", ["RES-RWS-01"]),
            ("source_type_code", "BIGINT", "Source type numeric code", [1, 2]),
            ("subsource_type_code", "BIGINT", "Sub-source type numeric code", [101, 102]),
            ("source_type_name", "STRING", "SURFACE / GROUND / OVERHEAD_TANK / GLSR / BOREWELL", ["SURFACE", "OVERHEAD_TANK"]),
            ("sub_source_type_name", "STRING", "RIVER / CANAL / RESERVOIR / OPEN_WELL", ["CANAL", "RESERVOIR"]),
            ("habitation_code", "STRING", "LGD / RWS habitation code served", ["281301001"]),
            ("population_benefited", "BIGINT", "Count of citizens benefiting from this water source", [4500, 12000]),
            ("water_quality", "STRING", "POTABLE / NON_POTABLE / SALINE / FLUORIDE_AFFECTED", ["POTABLE"]),
            ("yield_lpd", "STRING", "Yield in litres per day (LPD)", ["500000"]),
            ("source_condition", "STRING", "GOOD / REPAIRABLE / DEFIBRILLATING / ABANDONED", ["GOOD"]),
            ("source_status", "STRING", "FUNCTIONAL / NON_FUNCTIONAL / SEASONAL", ["FUNCTIONAL"]),
            ("safe_lpd", "BIGINT", "Safe drinking water volume in litres per day", [450000, 1100000]),
            ("unsafe_lpd", "BIGINT", "Unsafe/brackish water volume in litres per day", [0, 50000]),
            ("latitude", "DOUBLE", "Latitude", [17.8102, 17.9200]),
            ("longitude", "DOUBLE", "Longitude", [83.3501, 83.4210]),
            ("source_system", "STRING", "Source system", ["RWS_WATER_PORTAL"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
            ("updated_ts", "TIMESTAMP", "Update timestamp", ["2026-01-01 00:00:00"]),
            ("record_status", "STRING", "ACTIVE / RETIRED", ["ACTIVE"]),
        ],
        "relationships": [
            "ap_community360.dim_facility_reservoir canonical_facility_id joins 1:1 to dim_facility.canonical_facility_id.",
            "ap_community360.dim_facility_reservoir connects to fact_facility_service_reservoir via scheme expenditure."
        ],
        "business_terms": ["reservoir", "drinking_water", "rws", "yield_lpd", "water_quality", "safe_lpd", "dimension", "Iceberg"],
        "common_operations": [
            "join dim_facility_reservoir with dim_facility on canonical_facility_id",
            "aggregate total safe_lpd water capacity by district and mandal",
            "filter reservoirs with source_status = 'FUNCTIONAL' and water_quality = 'POTABLE'"
        ]
    },
    "fact_facility_service": {
        "description": "Generic facility service utilization fact table capturing period-grain footfall, throughput, occupancy, and revenue across all community facilities.",
        "primary_key": ["facility_service_id"],
        "columns": [
            ("facility_service_id", "BIGINT", "PK — surrogate", [901001, 901002]),
            ("canonical_facility_id", "STRING", "FK -> dim_facility.canonical_facility_id", ["FAC-00101", "FAC-00102"]),
            ("facility_type_id", "INT", "FK -> dim_facility_type.facility_type_id", [1, 2, 3]),
            ("geography_id", "BIGINT", "FK -> dim_geography.geography_id", [101001, 101002]),
            ("period_date", "DATE", "Period start date (first-of-month or day)", ["2026-01-01"]),
            ("period_grain", "STRING", "DAILY / MONTHLY / ANNUAL", ["MONTHLY"]),
            ("footfall", "BIGINT", "Visitors / patients / students / citizens in period", [1250, 4800]),
            ("beneficiaries_served", "BIGINT", "Distinct beneficiaries served count", [980, 3950]),
            ("throughput_units", "BIGINT", "Type-specific transaction/service volume delivered", [1500, 5200]),
            ("occupancy_pct", "DECIMAL(5,2)", "Occupancy or capacity utilization percentage", [82.50, 94.10]),
            ("revenue_amount", "DECIMAL(16,2)", "Revenue or tariff collected in INR", [0.00, 150000.00]),
            ("utilization_index", "DECIMAL(6,3)", "Ratio of actual throughput to design capacity (0-1+)", [0.850, 1.050]),
            ("source_system", "STRING", "Source system", ["FACILITY_SERVICE_DWH"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
        ],
        "relationships": [
            "ap_community360.fact_facility_service joins to dim_facility via canonical_facility_id.",
            "ap_community360.fact_facility_service joins to dim_facility_type via facility_type_id.",
            "ap_community360.fact_facility_service joins to dim_geography via geography_id."
        ],
        "business_terms": ["service", "utilization", "footfall", "occupancy", "throughput", "fact", "Iceberg"],
        "common_operations": [
            "sum footfall and beneficiaries_served by facility_type_id and period_date",
            "calculate average occupancy_pct across districts",
            "join fact_facility_service with dim_facility to analyze top utilized facilities"
        ]
    },
    "fact_facility_access": {
        "description": "Catchment bridge fact table linking habitations/geographies to facilities, measuring travel distance, travel time, and service catchment population.",
        "primary_key": ["facility_access_id"],
        "columns": [
            ("facility_access_id", "BIGINT", "PK — surrogate key", [701001, 701002]),
            ("geography_id", "BIGINT", "FK -> dim_geography.geography_id (habitation served)", [101001, 101002]),
            ("canonical_facility_id", "STRING", "FK -> dim_facility.canonical_facility_id", ["FAC-00101", "FAC-00102"]),
            ("facility_type_id", "INT", "FK -> dim_facility_type.facility_type_id", [1, 2]),
            ("distance_km", "DECIMAL(7,3)", "Distance from habitation centroid to facility in kilometers", [1.250, 3.800]),
            ("travel_time_min", "DECIMAL(7,2)", "Estimated travel time in minutes", [15.00, 32.50]),
            ("is_nearest_of_type", "BOOLEAN", "Whether this is the nearest facility of this type to habitation", [True, False]),
            ("within_norm_distance", "BOOLEAN", "Whether distance meets planning norm radius", [True, False]),
            ("population_served", "BIGINT", "Population mapped to facility in this habitation", [3500, 8900]),
            ("households_served", "BIGINT", "Households mapped to facility in this habitation", [850, 2100]),
            ("computed_date", "DATE", "Access network computation date", ["2026-01-01"]),
            ("source_system", "STRING", "Source system", ["GIS_ACCESSIBILITY_ENGINE"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
        ],
        "relationships": [
            "ap_community360.fact_facility_access joins to dim_facility via canonical_facility_id.",
            "ap_community360.fact_facility_access joins to dim_geography via geography_id.",
            "ap_community360.fact_facility_access joins to dim_facility_type via facility_type_id."
        ],
        "business_terms": ["access", "accessibility", "catchment", "travel_distance", "travel_time", "norm_distance", "fact", "Iceberg"],
        "common_operations": [
            "calculate percentage of habitations within norm distance for schools or hospitals",
            "find unserved habitations where is_nearest_of_type = True and within_norm_distance = False",
            "aggregate population_served by facility and district"
        ]
    },
    "fact_facility_service_rbk": {
        "description": "Service utilization fact table for Rythu Bharosa Kendrams (RBK) capturing farmer footfall, agricultural inputs dispensed, and advisory throughput.",
        "primary_key": ["facility_service_id"],
        "columns": [
            ("facility_service_id", "BIGINT", "PK — surrogate", [601001, 601002]),
            ("canonical_facility_id", "STRING", "FK -> dim_facility.canonical_facility_id", ["FAC-RBK-001"]),
            ("facility_type_id", "INT", "FK -> dim_facility_type (denormalised for slicing)", [5, 6]),
            ("geography_id", "BIGINT", "FK -> dim_geography", [101001, 101002]),
            ("period_date", "DATE", "Period start date", ["2026-01-01"]),
            ("period_grain", "STRING", "DAILY / MONTHLY", ["MONTHLY"]),
            ("footfall", "BIGINT", "Farmer footfall count in period", [420, 950]),
            ("beneficiaries_served", "BIGINT", "Distinct farmers receiving services", [380, 890]),
            ("throughput_units", "BIGINT", "Input transactions (seeds, fertilizers, soil testing) completed", [510, 1150]),
            ("occupancy_pct", "DECIMAL(5,2)", "Capacity utilization percentage", [78.20, 89.50]),
            ("revenue_amount", "DECIMAL(16,2)", "Input procurement and service turnover in INR", [850000.00, 1920000.00]),
            ("utilization_index", "DECIMAL(6,3)", "Actual vs target utilization ratio (0-1+)", [0.920, 1.150]),
            ("source_system", "STRING", "Source system", ["RBK_PORTAL_AP"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
        ],
        "relationships": [
            "ap_community360.fact_facility_service_rbk joins to dim_facility via canonical_facility_id.",
            "ap_community360.fact_facility_service_rbk joins to dim_geography via geography_id.",
            "ap_community360.fact_facility_service_rbk relates to ap_citizen360.dim_agriculture_profile for farmer beneficiaries."
        ],
        "business_terms": ["rbk", "rythu_bharosa", "farmer", "agriculture", "seeds", "fertilizer", "fact", "Iceberg"],
        "common_operations": [
            "sum beneficiaries_served and revenue_amount across RBKs by district",
            "join fact_facility_service_rbk with dim_facility on canonical_facility_id"
        ]
    },
    "fact_facility_access_rbk": {
        "description": "Accessibility catchment fact table for Rythu Bharosa Kendrams measuring travel distance and farmer coverage for each village.",
        "primary_key": ["facility_access_id"],
        "columns": [
            ("facility_access_id", "BIGINT", "PK — surrogate", [501001, 501002]),
            ("geography_id", "BIGINT", "FK -> dim_geography (habitation served)", [101001, 101002]),
            ("canonical_facility_id", "STRING", "FK -> dim_facility.canonical_facility_id", ["FAC-RBK-001"]),
            ("facility_type_id", "INT", "FK -> dim_facility_type", [5, 6]),
            ("distance_km", "DECIMAL(7,3)", "Distance from habitation to nearest RBK in kilometers", [1.100, 2.500]),
            ("travel_time_min", "DECIMAL(7,2)", "Estimated travel time in minutes", [12.00, 25.00]),
            ("is_nearest_of_type", "BOOLEAN", "Nearest RBK to habitation flag", [True, False]),
            ("within_norm_distance", "BOOLEAN", "Meets 3 KM planning norm flag", [True, False]),
            ("population_served", "BIGINT", "Agricultural population mapped", [2400, 5100]),
            ("households_served", "BIGINT", "Farmer households mapped", [620, 1250]),
            ("computed_date", "DATE", "Computation date", ["2026-01-01"]),
            ("source_system", "STRING", "Source system", ["RBK_GIS_ENGINE"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
        ],
        "relationships": [
            "ap_community360.fact_facility_access_rbk joins to dim_facility via canonical_facility_id.",
            "ap_community360.fact_facility_access_rbk joins to dim_geography via geography_id."
        ],
        "business_terms": ["rbk_access", "farmer_catchment", "accessibility", "norm_distance", "fact", "Iceberg"],
        "common_operations": [
            "calculate percentage of farmer households with an RBK within 3 km norm",
            "join fact_facility_access_rbk with dim_facility on canonical_facility_id"
        ]
    },
    "fact_facility_anganwadi_service": {
        "description": "Daily and monthly nutritional supplementation and preschool education delivery fact table for Anganwadi centres.",
        "primary_key": ["canonical_facility_id", "snapshot_date"],
        "columns": [
            ("canonical_facility_id", "STRING", "FK -> dim_facility.canonical_facility_id", ["FAC-AWC-001"]),
            ("snapshot_date", "DATE", "Service reporting date", ["2026-01-01"]),
            ("rice_qty", "DECIMAL(18,3)", "Raw rice distributed in kilograms", [120.500, 240.000]),
            ("dal_qty", "DECIMAL(18,3)", "Dal distributed in kilograms", [35.200, 68.000]),
            ("oil_qty", "DECIMAL(18,3)", "Cooking oil distributed in litres", [15.000, 30.000]),
            ("ragi_flour_qty", "DECIMAL(18,3)", "Ragi flour distributed in kilograms", [25.000, 50.000]),
            ("multigrain_atta_qty", "DECIMAL(18,3)", "Multigrain flour distributed in kilograms", [20.000, 40.000]),
            ("jaggery_qty", "DECIMAL(18,3)", "Jaggery distributed in kilograms", [12.000, 25.000]),
            ("groundnut_chikki_qty", "DECIMAL(18,3)", "Chikki distributed in kilograms", [18.500, 36.000]),
            ("dry_dates_qty", "DECIMAL(18,3)", "Dry dates distributed in kilograms", [10.000, 20.000]),
            ("rice_flakes_qty", "DECIMAL(18,3)", "Rice flakes / poha in kilograms", [15.000, 30.000]),
            ("rice_pse_qty", "DECIMAL(18,3)", "Preschool hot meal rice in kilograms", [45.000, 90.000]),
            ("dal_pse_qty", "DECIMAL(18,3)", "Preschool hot meal dal in kilograms", [12.000, 24.000]),
            ("oil_pse_qty", "DECIMAL(18,3)", "Preschool cooking oil in litres", [6.000, 12.000]),
            ("egg_pse_qty", "DECIMAL(18,3)", "Preschool eggs supplied count", [150.000, 300.000]),
            ("milk_pse_qty", "DECIMAL(18,3)", "Preschool milk supplied in litres", [25.000, 50.000]),
            ("pl_e1_count", "DECIMAL(18,3)", "Pregnant women Stage 1 count", [8.000, 15.000]),
            ("pl_e3_count", "DECIMAL(18,3)", "Pregnant women Stage 3 count", [10.000, 18.000]),
            ("pl_m_count", "DECIMAL(18,3)", "Lactating mothers count", [12.000, 22.000]),
            ("thr_e1_count", "DECIMAL(18,3)", "Take Home Ration Stage 1 recipients", [15.000, 30.000]),
            ("thr_e3_count", "DECIMAL(18,3)", "Take Home Ration Stage 3 recipients", [18.000, 35.000]),
            ("thr_m_count", "DECIMAL(18,3)", "Take Home Ration lactating mothers", [14.000, 28.000]),
            ("pse_e1_count", "DECIMAL(18,3)", "Preschool education age 3-4 count", [12.000, 25.000]),
            ("pse_e2_count", "DECIMAL(18,3)", "Preschool education age 4-5 count", [14.000, 28.000]),
            ("pse_e3_count", "DECIMAL(18,3)", "Preschool education age 5-6 count", [16.000, 32.000]),
            ("pse_e4_count", "DECIMAL(18,3)", "Preschool education advanced count", [5.000, 10.000]),
            ("pse_m_count", "DECIMAL(18,3)", "Preschool miscellaneous attendance", [2.000, 4.000]),
            ("total_food_qty", "DECIMAL(18,3)", "Total food commodities distributed in kilograms", [320.000, 650.000]),
            ("total_thr_beneficiaries", "DECIMAL(18,3)", "Total Take Home Ration beneficiaries count", [47.000, 93.000]),
            ("total_pse_beneficiaries", "DECIMAL(18,3)", "Total preschool beneficiaries attending", [49.000, 99.000]),
            ("total_preschool_beneficiaries", "DECIMAL(18,3)", "Total preschool children registered", [52.000, 105.000]),
            ("total_nutrition_beneficiaries", "DECIMAL(18,3)", "Total nutrition beneficiaries served", [99.000, 198.000]),
            ("source_system", "STRING", "Source system", ["POSHAN_TRACKER_AP"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
            ("updated_ts", "TIMESTAMP", "Update timestamp", ["2026-01-01 00:00:00"]),
            ("record_status", "STRING", "ACTIVE / RETIRED", ["ACTIVE"]),
        ],
        "relationships": [
            "ap_community360.fact_facility_anganwadi_service joins to dim_facility via canonical_facility_id.",
            "ap_community360.fact_facility_anganwadi_service joins to dim_facility_anganwadi via canonical_facility_id."
        ],
        "business_terms": ["anganwadi_service", "nutrition", "thr", "pse", "preschool", "food_qty", "fact", "Iceberg"],
        "common_operations": [
            "sum total_food_qty and total_nutrition_beneficiaries across Anganwadis by date",
            "calculate average preschool children count per centre",
            "join fact_facility_anganwadi_service with dim_facility on canonical_facility_id"
        ]
    },
    "fact_facility_angwanwadi_access": {
        "description": "Accessibility catchment fact table linking households directly to nearest Anganwadi Centres, calculating distance and travel time.",
        "primary_key": ["facility_access_id"],
        "columns": [
            ("facility_access_id", "BIGINT", "PK — surrogate key", [401001, 401002]),
            ("household_id", "STRING", "FK -> dim_household.household_id in ap_citizen360", ["HH-AP-00101"]),
            ("canonical_facility_id", "STRING", "FK -> dim_facility.canonical_facility_id", ["FAC-AWC-001"]),
            ("facility_type_id", "INT", "FK -> dim_facility_type.facility_type_id", [3, 4]),
            ("geography_id", "BIGINT", "FK -> dim_geography.geography_id", [101001, 101002]),
            ("distance_km", "DECIMAL(7,3)", "Distance from household to nearest Anganwadi Centre", [0.450, 1.200]),
            ("travel_time_min", "DECIMAL(7,2)", "Estimated walking travel time in minutes", [6.00, 15.00]),
            ("is_nearest_of_type", "BOOLEAN", "Nearest Anganwadi Centre indicator", [True, False]),
            ("within_norm_distance", "BOOLEAN", "TRUE when distance <= 2 KM norm", [True, False]),
            ("computed_date", "DATE", "Accessibility computation date", ["2026-01-01"]),
            ("source_system", "STRING", "Source system", ["AWC_GIS_ENGINE"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
        ],
        "relationships": [
            "ap_community360.fact_facility_angwanwadi_access household_id joins to ap_citizen360.dim_household.household_id.",
            "ap_community360.fact_facility_angwanwadi_access joins to dim_facility via canonical_facility_id.",
            "ap_community360.fact_facility_angwanwadi_access joins to dim_geography via geography_id."
        ],
        "business_terms": ["awc_access", "household_bridge", "catchment", "within_norm", "fact", "Iceberg"],
        "common_operations": [
            "join fact_facility_angwanwadi_access with ap_citizen360.dim_household on household_id",
            "calculate percentage of households within 2 km of an Anganwadi centre",
            "find households where within_norm_distance = False"
        ]
    },
    "fact_facility_coverage_angwanwadi": {
        "description": "Catchment population and household coverage summary snapshot for Anganwadi centres.",
        "primary_key": ["facility_coverage_id"],
        "columns": [
            ("facility_coverage_id", "BIGINT", "PK — surrogate key", [301001, 301002]),
            ("canonical_facility_id", "STRING", "FK -> dim_facility.canonical_facility_id", ["FAC-AWC-001"]),
            ("facility_type_id", "INT", "FK -> dim_facility_type", [3, 4]),
            ("geography_id", "BIGINT", "FK -> dim_geography", [101001, 101002]),
            ("snapshot_date", "DATE", "Snapshot evaluation date", ["2026-01-01"]),
            ("households_served", "BIGINT", "Count of households served", [320, 540]),
            ("population_served", "BIGINT", "Total population served", [1200, 2100]),
            ("population_within_travel_threshold", "BIGINT", "Population living within 2km walking threshold", [1150, 1980]),
            ("population_outside_travel_threshold", "BIGINT", "Population living beyond 2km walking threshold", [50, 120]),
            ("average_delivery_distance_km", "DECIMAL(8,3)", "Average distance to served households", [0.650, 0.850]),
            ("average_delivery_time_minutes", "DECIMAL(8,2)", "Average travel time in minutes", [8.50, 12.00]),
            ("max_distance_km", "DECIMAL(8,3)", "Maximum distance to any served household", [1.800, 2.400]),
            ("phc_service_coverage_percentage", "DECIMAL(6,2)", "Service coverage percentage", [95.80, 92.40]),
            ("source_system", "STRING", "Source system", ["AWC_COVERAGE_ENGINE"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
        ],
        "relationships": [
            "ap_community360.fact_facility_coverage_angwanwadi joins to dim_facility via canonical_facility_id.",
            "ap_community360.fact_facility_coverage_angwanwadi joins to dim_geography via geography_id."
        ],
        "business_terms": ["awc_coverage", "population_served", "households_served", "coverage_percentage", "fact", "Iceberg"],
        "common_operations": [
            "join fact_facility_coverage_angwanwadi with dim_facility on canonical_facility_id",
            "calculate average coverage percentage across districts"
        ]
    },
    "fact_facility_service_phc": {
        "description": "Clinical and infrastructure capacity utilization fact table for Primary Health Centres (PHC), tracking doctor staffing, bed availability, and ward occupancy.",
        "primary_key": ["facility_service_id"],
        "columns": [
            ("facility_service_id", "BIGINT", "PK — surrogate", [201001, 201002]),
            ("canonical_facility_id", "STRING", "FK -> dim_facility.canonical_facility_id", ["FAC-PHC-001"]),
            ("facility_type_id", "BIGINT", "FK -> dim_facility_type", [2, 3]),
            ("geography_id", "BIGINT", "FK -> dim_geography", [101001, 101002]),
            ("doctor_count", "BIGINT", "Active duty doctors count", [3, 6]),
            ("total_beds", "BIGINT", "Total inpatient beds", [12, 30]),
            ("ward_count", "BIGINT", "Number of functional wards", [2, 5]),
            ("block_count", "BIGINT", "Number of functional clinical blocks", [1, 3]),
            ("floor_count", "BIGINT", "Number of building floors", [1, 2]),
            ("bed_per_doctor_ratio", "DECIMAL(18,2)", "Beds per doctor staffing ratio", [4.00, 5.00]),
            ("source_system", "STRING", "Source system", ["HMIS_PHC_CLINICAL"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
        ],
        "relationships": [
            "ap_community360.fact_facility_service_phc joins to dim_facility via canonical_facility_id.",
            "ap_community360.fact_facility_service_phc joins to dim_facility_phc via canonical_facility_id.",
            "ap_community360.fact_facility_service_phc joins to dim_geography via geography_id."
        ],
        "business_terms": ["phc_service", "doctors", "beds", "bed_doctor_ratio", "wards", "fact", "Iceberg"],
        "common_operations": [
            "join fact_facility_service_phc with dim_facility on canonical_facility_id",
            "calculate average doctor_count and total_beds across mandals",
            "filter PHCs where bed_per_doctor_ratio > 6.0"
        ]
    },
    "fact_facility_access_phc": {
        "description": "Accessibility catchment fact table for Primary Health Centres (PHC) evaluating travel distance, travel time, and population served.",
        "primary_key": ["facility_access_id"],
        "columns": [
            ("facility_access_id", "BIGINT", "PK — surrogate key", [101001, 101002]),
            ("geography_id", "BIGINT", "FK -> dim_geography (Village served)", [101001, 101002]),
            ("canonical_facility_id", "STRING", "FK -> dim_facility", ["FAC-PHC-001"]),
            ("facility_type_id", "INT", "FK -> dim_facility_type", [2, 3]),
            ("distance_km", "DECIMAL(7,3)", "Distance from household/village centroid to nearest PHC", [2.500, 6.200]),
            ("travel_time_min", "DECIMAL(7,2)", "Estimated travel time in minutes", [18.00, 42.00]),
            ("is_nearest_phc", "BOOLEAN", "Nearest PHC/UPHC indicator for habitation", [True, False]),
            ("within_norm_distance", "BOOLEAN", "Within healthcare service radius threshold (5 KM)", [True, False]),
            ("population_served", "BIGINT", "Population mapped to this PHC", [15000, 28000]),
            ("households_served", "BIGINT", "Households mapped to this PHC", [3800, 7200]),
            ("computed_date", "DATE", "Access computation date", ["2026-01-01"]),
            ("source_system", "STRING", "Source system", ["PHC_GIS_ENGINE"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
        ],
        "relationships": [
            "ap_community360.fact_facility_access_phc joins to dim_facility via canonical_facility_id.",
            "ap_community360.fact_facility_access_phc joins to dim_geography via geography_id."
        ],
        "business_terms": ["phc_access", "travel_distance", "travel_time", "population_served", "norm_distance", "fact", "Iceberg"],
        "common_operations": [
            "join fact_facility_access_phc with dim_facility on canonical_facility_id",
            "calculate percentage of villages with a PHC within 5 km",
            "sum population_served by PHC"
        ]
    },
    "fact_facility_coverage_phc": {
        "description": "Primary Health Centre catchment population coverage and travel-threshold summary snapshot table.",
        "primary_key": ["facility_coverage_id"],
        "columns": [
            ("facility_coverage_id", "BIGINT", "PK — surrogate key", [81001, 81002]),
            ("canonical_facility_id", "STRING", "FK -> dim_facility.canonical_facility_id", ["FAC-PHC-001"]),
            ("facility_type_id", "INT", "FK -> dim_facility_type", [2, 3]),
            ("geography_id", "BIGINT", "FK -> dim_geography", [101001, 101002]),
            ("snapshot_date", "DATE", "Snapshot evaluation date", ["2026-01-01"]),
            ("households_served", "BIGINT", "Households served in catchment", [6500, 14200]),
            ("population_served", "BIGINT", "Total population served in catchment", [26000, 58000]),
            ("population_within_travel_threshold", "BIGINT", "Population living within 30 min travel threshold", [24200, 52100]),
            ("population_outside_travel_threshold", "BIGINT", "Population living outside 30 min travel threshold", [1800, 5900]),
            ("average_delivery_distance_km", "DECIMAL(8,3)", "Average access distance in kilometers", [3.200, 4.800]),
            ("average_delivery_time_minutes", "DECIMAL(8,2)", "Average travel time in minutes", [20.50, 32.00]),
            ("max_distance_km", "DECIMAL(8,3)", "Maximum distance in catchment", [7.500, 11.200]),
            ("phc_service_coverage_percentage", "DECIMAL(6,2)", "PHC healthcare coverage percentage", [93.07, 89.82]),
            ("source_system", "STRING", "Source system", ["HMIS_COVERAGE"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
        ],
        "relationships": [
            "ap_community360.fact_facility_coverage_phc joins to dim_facility via canonical_facility_id.",
            "ap_community360.fact_facility_coverage_phc joins to dim_geography via geography_id."
        ],
        "business_terms": ["phc_coverage", "population_served", "coverage_percentage", "travel_threshold", "fact", "Iceberg"],
        "common_operations": [
            "join fact_facility_coverage_phc with dim_facility on canonical_facility_id",
            "filter PHCs where phc_service_coverage_percentage < 80.0"
        ]
    },
    "fact_facility_access_fps": {
        "description": "Accessibility catchment fact table linking households to nearest Fair Price Shops (FPS / Ration Shops) for PDS commodity collection.",
        "primary_key": ["facility_access_id"],
        "columns": [
            ("facility_access_id", "BIGINT", "PK — surrogate key", [71001, 71002]),
            ("household_id", "STRING", "FK -> dim_household.household_id in ap_citizen360", ["HH-AP-00101"]),
            ("canonical_facility_id", "STRING", "FK -> dim_facility.canonical_facility_id", ["FAC-FPS-001"]),
            ("facility_type_id", "INT", "FK -> dim_facility_type", [7, 8]),
            ("geography_id", "BIGINT", "FK -> dim_geography.geography_id", [101001, 101002]),
            ("distance_km", "DECIMAL(7,3)", "Distance from household to nearest FPS", [0.850, 1.950]),
            ("travel_time_min", "DECIMAL(7,2)", "Estimated walking travel time in minutes", [10.00, 22.00]),
            ("is_nearest_of_type", "BOOLEAN", "Nearest FPS indicator for household", [True, False]),
            ("within_norm_distance", "BOOLEAN", "Within norm distance (<= 2 KM) flag", [True, False]),
            ("computed_date", "DATE", "Accessibility computation date", ["2026-01-01"]),
            ("source_system", "STRING", "Source system", ["FPS_GIS_ENGINE"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
        ],
        "relationships": [
            "ap_community360.fact_facility_access_fps household_id joins to ap_citizen360.dim_household.household_id.",
            "ap_community360.fact_facility_access_fps joins to dim_facility via canonical_facility_id.",
            "ap_community360.fact_facility_access_fps joins to dim_geography via geography_id."
        ],
        "business_terms": ["fps_access", "ration_distance", "household_bridge", "norm_distance", "fact", "Iceberg"],
        "common_operations": [
            "join fact_facility_access_fps with ap_citizen360.dim_household on household_id",
            "calculate percentage of households having a ration shop within 1.5 km",
            "find households assigned to mobile FPS units"
        ]
    },
    "fact_facility_service_fps": {
        "description": "Transaction-level public distribution service (PDS) fact table recording ration commodity disbursement to beneficiaries at Fair Price Shops.",
        "primary_key": ["facility_service_id"],
        "columns": [
            ("facility_service_id", "BIGINT", "PK — surrogate key", [61001, 61002]),
            ("canonical_facility_id", "STRING", "FK -> dim_facility.canonical_facility_id", ["FAC-FPS-001"]),
            ("service_date", "DATE", "Commodity disbursement transaction date", ["2026-01-10"]),
            ("scheme_id", "STRING", "FK -> dim_scheme.scheme_id in ap_citizen360 (e.g. NFSA / PMGKAY / STATE_PDS)", ["SCHEME-PDS-01"]),
            ("beneficiary_id", "STRING", "FK -> dim_person.person_id in ap_citizen360", ["AP-CIT-00101"]),
            ("commodity_code", "STRING", "Commodity code: RICE, SUGAR, DAL, KEROSENE, WHEAT", ["RICE", "SUGAR"]),
            ("commodity_quantity", "DECIMAL(12,2)", "Quantity disbursed in kilograms or litres", [25.00, 1.00]),
            ("transaction_amount", "DECIMAL(16,2)", "Amount paid by beneficiary in INR", [0.00, 17.00]),
            ("subsidy_amount", "DECIMAL(16,2)", "Government subsidy amount in INR", [925.00, 25.00]),
            ("household_units", "INT", "Number of family units on ration card", [4, 5]),
            ("carry_forward_quantity", "DECIMAL(12,2)", "Balance quantity carried forward", [0.00]),
            ("commodity_value", "DECIMAL(16,2)", "Total economic value of disbursed goods", [925.00, 42.00]),
            ("transaction_count", "INT", "Transaction sequence number", [1, 2]),
            ("service_status", "STRING", "DISBURSED / PARTIAL / FAILED", ["DISBURSED"]),
            ("distribution_mode", "STRING", "BIOMETRIC / IRIS / OTP / MANUAL_OVERRIDE", ["BIOMETRIC", "IRIS"]),
            ("authentication_type", "STRING", "AADHAAR_FP / AADHAAR_IRIS / FACIAL_RECOGNITION", ["AADHAAR_FP"]),
            ("source_system", "STRING", "Source system", ["EPOS_TRANSACTIONS"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
            ("updated_ts", "TIMESTAMP", "Update timestamp", ["2026-01-01 00:00:00"]),
            ("record_status", "STRING", "ACTIVE / REVERSED", ["ACTIVE"]),
        ],
        "relationships": [
            "ap_community360.fact_facility_service_fps canonical_facility_id joins to dim_facility.canonical_facility_id.",
            "ap_community360.fact_facility_service_fps beneficiary_id joins to ap_citizen360.dim_person.person_id.",
            "ap_community360.fact_facility_service_fps scheme_id joins to ap_citizen360.dim_scheme.scheme_id."
        ],
        "business_terms": ["pds_transaction", "ration_disbursement", "subsidy", "epos", "rice", "beneficiary", "fact", "Iceberg"],
        "common_operations": [
            "join fact_facility_service_fps with ap_citizen360.dim_person on beneficiary_id",
            "join fact_facility_service_fps with ap_citizen360.dim_scheme on scheme_id",
            "sum commodity_quantity and subsidy_amount grouped by commodity_code and month"
        ]
    },
    "fact_facility_coverage_fps": {
        "description": "Fair Price Shop catchment population and ration card holder coverage summary table.",
        "primary_key": ["facility_coverage_id"],
        "columns": [
            ("facility_coverage_id", "BIGINT", "PK — surrogate key", [51001, 51002]),
            ("canonical_facility_id", "STRING", "FK -> dim_facility.canonical_facility_id", ["FAC-FPS-001"]),
            ("facility_type_id", "INT", "FK -> dim_facility_type", [7, 8]),
            ("geography_id", "BIGINT", "FK -> dim_geography", [101001, 101002]),
            ("snapshot_date", "DATE", "Snapshot evaluation date", ["2026-01-01"]),
            ("households_served", "BIGINT", "Ration card households served", [450, 820]),
            ("population_served", "BIGINT", "Population served count", [1800, 3280]),
            ("fps_beneficiaries_served", "BIGINT", "Active PDS beneficiaries served count", [1750, 3190]),
            ("population_within_travel_threshold", "BIGINT", "Population within 2km walking threshold", [1720, 3120]),
            ("population_outside_travel_threshold", "BIGINT", "Population beyond 2km walking threshold", [80, 160]),
            ("average_delivery_distance_km", "DECIMAL(8,3)", "Average travel distance in kilometers", [0.920, 1.150]),
            ("average_delivery_time_minutes", "DECIMAL(8,2)", "Average travel time in minutes", [11.00, 14.50]),
            ("max_distance_km", "DECIMAL(8,3)", "Maximum distance to any assigned cardholder", [2.100, 2.800]),
            ("fps_service_coverage_percentage", "DECIMAL(6,2)", "PDS ration coverage percentage", [97.22, 97.25]),
            ("source_system", "STRING", "Source system", ["FPS_COVERAGE_ENGINE"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
        ],
        "relationships": [
            "ap_community360.fact_facility_coverage_fps joins to dim_facility via canonical_facility_id.",
            "ap_community360.fact_facility_coverage_fps joins to dim_geography via geography_id."
        ],
        "business_terms": ["fps_coverage", "ration_cards", "pds_coverage", "population_served", "fact", "Iceberg"],
        "common_operations": [
            "join fact_facility_coverage_fps with dim_facility on canonical_facility_id",
            "calculate average pds coverage percentage across mandals"
        ]
    },
    "fact_facility_access_blood_bank": {
        "description": "Accessibility catchment fact table linking households and healthcare units to blood banks, measuring transit distances and emergency response time.",
        "primary_key": ["facility_access_id"],
        "columns": [
            ("facility_access_id", "BIGINT", "PK — surrogate key", [41001, 41002]),
            ("household_id", "STRING", "FK -> dim_household.household_id in ap_citizen360", ["HH-AP-00101"]),
            ("canonical_facility_id", "STRING", "FK -> dim_facility.canonical_facility_id", ["FAC-BLD-001"]),
            ("facility_type_id", "INT", "FK -> dim_facility_type", [9, 10]),
            ("geography_id", "BIGINT", "FK -> dim_geography", [101001, 101002]),
            ("distance_km", "DECIMAL(7,3)", "Distance to nearest blood bank in kilometers", [4.500, 12.800]),
            ("travel_time_min", "DECIMAL(7,2)", "Estimated vehicular transit time in minutes", [12.00, 30.00]),
            ("is_nearest_of_type", "BOOLEAN", "Nearest blood bank indicator", [True, False]),
            ("within_norm_distance", "BOOLEAN", "Within norm distance (<= 15 KM / 45 min) flag", [True, False]),
            ("computed_date", "DATE", "Accessibility computation date", ["2026-01-01"]),
            ("source_system", "STRING", "Source system", ["BLOOD_BANK_GIS"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
        ],
        "relationships": [
            "ap_community360.fact_facility_access_blood_bank household_id joins to ap_citizen360.dim_household.household_id.",
            "ap_community360.fact_facility_access_blood_bank joins to dim_facility via canonical_facility_id.",
            "ap_community360.fact_facility_access_blood_bank joins to dim_geography via geography_id."
        ],
        "business_terms": ["blood_bank_access", "emergency_transit", "catchment", "travel_time", "fact", "Iceberg"],
        "common_operations": [
            "join fact_facility_access_blood_bank with ap_citizen360.dim_household on household_id",
            "calculate percentage of households having blood bank access within 30 minutes",
            "filter areas with within_norm_distance = False"
        ]
    },
    "fact_facility_coverage_blood_bank": {
        "description": "Blood bank regional catchment summary table tracking hospital and population coverage within emergency travel thresholds.",
        "primary_key": ["facility_coverage_id"],
        "columns": [
            ("facility_coverage_id", "BIGINT", "PK — surrogate key", [31001, 31002]),
            ("canonical_facility_id", "STRING", "FK -> dim_facility.canonical_facility_id", ["FAC-BLD-001"]),
            ("facility_type_id", "INT", "FK -> dim_facility_type", [9, 10]),
            ("geography_id", "BIGINT", "FK -> dim_geography", [101001, 101002]),
            ("snapshot_date", "DATE", "Snapshot evaluation date", ["2026-01-01"]),
            ("households_served", "BIGINT", "Households in blood service catchment", [45000, 110000]),
            ("population_served", "BIGINT", "Total population in blood service catchment", [180000, 440000]),
            ("hospitals_in_catchment_count", "BIGINT", "Count of hospitals and nursing homes served", [15, 38]),
            ("population_within_travel_threshold", "BIGINT", "Population within 45 min transit threshold", [168000, 410000]),
            ("population_outside_travel_threshold", "BIGINT", "Population beyond 45 min transit threshold", [12000, 30000]),
            ("average_delivery_distance_km", "DECIMAL(8,3)", "Average delivery distance in kilometers", [8.500, 11.200]),
            ("average_delivery_time_minutes", "DECIMAL(8,2)", "Average delivery transit time in minutes", [22.00, 28.50]),
            ("max_distance_km", "DECIMAL(8,3)", "Maximum distance to any covered health facility", [22.400, 35.000]),
            ("blood_service_coverage_percentage", "DECIMAL(6,2)", "Catchment coverage percentage", [93.33, 93.18]),
            ("source_system", "STRING", "Source system", ["BLOOD_BANK_COVERAGE_ENGINE"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
        ],
        "relationships": [
            "ap_community360.fact_facility_coverage_blood_bank joins to dim_facility via canonical_facility_id.",
            "ap_community360.fact_facility_coverage_blood_bank joins to dim_geography via geography_id."
        ],
        "business_terms": ["blood_coverage", "hospitals_in_catchment", "emergency_coverage", "population_served", "fact", "Iceberg"],
        "common_operations": [
            "join fact_facility_coverage_blood_bank with dim_facility on canonical_facility_id",
            "sum hospitals_in_catchment_count and population_served by district"
        ]
    },
    "fact_facility_service_reservoir": {
        "description": "Drinking water supply scheme and reservoir expenditure fact table recording sanctions, estimated costs, expenditure, and project completion status.",
        "primary_key": ["facility_service_id"],
        "columns": [
            ("facility_service_id", "BIGINT", "PK — surrogate key", [21001, 21002]),
            ("service_date", "STRING", "Service/transaction reporting date", ["2026-01-01"]),
            ("scheme_name", "STRING", "Scheme name (Jal Jeevan Mission, RWS Piped Water Scheme)", ["Jal Jeevan Mission", "NABARD RIDF"]),
            ("scheme_type", "STRING", "CPWS / MVS / SVS / SOLAR_PUMP", ["CPWS", "MVS"]),
            ("scheme_category", "STRING", "RURAL_DRINKING_WATER / URBAN_WATER_SUPPLY", ["RURAL_DRINKING_WATER"]),
            ("sanction_year", "STRING", "Financial sanction year (e.g. 2023-24)", ["2023-24", "2024-25"]),
            ("estimated_cost", "DECIMAL(18,2)", "Administrative sanction cost in INR", [45000000.00, 120000000.00]),
            ("expenditure", "DECIMAL(18,2)", "Cumulative expenditure incurred in INR", [38000000.00, 95000000.00]),
            ("cost_utilization_percentage", "DECIMAL(10,2)", "Fund utilization percentage", [84.44, 79.17]),
            ("completion_date", "STRING", "Target or actual project completion date", ["2025-12-31"]),
            ("source_system", "STRING", "Source system", ["RWS_WORKS_ACCOUNTING"]),
            ("batch_id", "STRING", "Batch ID", ["BATCH_2026_01"]),
            ("load_ts", "TIMESTAMP", "Load timestamp", ["2026-01-01 00:00:00"]),
            ("updated_ts", "TIMESTAMP", "Update timestamp", ["2026-01-01 00:00:00"]),
            ("record_status", "STRING", "ACTIVE / COMPLETED", ["ACTIVE"]),
        ],
        "relationships": [
            "ap_community360.fact_facility_service_reservoir joins with dim_facility_reservoir via water supply scheme mappings.",
            "ap_community360.fact_facility_service_reservoir connects to ap_citizen360.fact_scheme_disbursement for state water infrastructure expenditure."
        ],
        "business_terms": ["water_scheme", "jal_jeevan_mission", "reservoir_expenditure", "sanction_cost", "fact", "Iceberg"],
        "common_operations": [
            "sum estimated_cost and expenditure grouped by scheme_name and sanction_year",
            "calculate average cost_utilization_percentage across water supply projects"
        ]
    }
}

for tbl_name, info in tables.items():
    yaml_path = DEST_DIR / f"{tbl_name}.yaml"
    
    # Build raw DDL string
    col_ddl_lines = []
    for col_name, ctype, cdesc, samples in info["columns"]:
        col_ddl_lines.append(f"    `{col_name}` {ctype}")
    raw_ddl = f"  CREATE EXTERNAL TABLE `ap_community360`.`{tbl_name}`(\n" + ",\n".join(col_ddl_lines) + "\n  )"
    
    # Build columns list
    col_docs = []
    for col_name, ctype, cdesc, samples in info["columns"]:
        cdict = {
            "name": col_name,
            "type": ctype,
            "nullable": col_name not in info["primary_key"],
            "description": cdesc,
        }
        if samples:
            cdict["sample_values"] = samples
        col_docs.append(cdict)
        
    doc = {
        "database": "ap_community360",
        "table": tbl_name,
        "department": "ap_community360",
        "description": info["description"],
        "table_format": "ICEBERG",
        "location": f"hdfs://ap-datalake/CURATED/ap_community360/{tbl_name}",
        "tblproperties": {
            "engine.hive.enabled": "true",
            "external": "true",
            "parquet.compression": "SNAPPY",
            "table_type": "ICEBERG",
            "write.delete.mode": "merge-on-read",
            "write.format.default": "parquet",
            "write.merge.mode": "merge-on-read",
            "write.update.mode": "merge-on-read",
        },
        "source_file": "community360 PDFs",
        "raw_ddl": raw_ddl,
        "columns": col_docs,
        "primary_key": info["primary_key"],
        "relationships": info["relationships"],
        "business_terms": info["business_terms"],
        "common_operations": info["common_operations"],
    }
    
    with open(yaml_path, "w", encoding="utf-8") as f:
        yaml.dump(doc, f, sort_keys=False, width=120, allow_unicode=True)

print(f"Successfully generated {len(tables)} YAML files in {DEST_DIR}")

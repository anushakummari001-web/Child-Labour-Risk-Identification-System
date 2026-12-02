-- ============================================================
-- Child Labour Risk Identification System
-- Database: child_labour_risk
-- MySQL 8.0+
-- ============================================================

DROP DATABASE IF EXISTS child_labour_risk;
CREATE DATABASE child_labour_risk CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE child_labour_risk;

-- ------------------------------------------------------------
-- users
-- NOTE: password_hash holds a salted werkzeug pbkdf2:sha256 hash
-- (generate_password_hash / check_password_hash), never a plain-text
-- password. VARCHAR(255) is sized to fit that hash format comfortably.
-- ------------------------------------------------------------
CREATE TABLE users (
    user_id         INT AUTO_INCREMENT PRIMARY KEY,
    username        VARCHAR(50)  NOT NULL UNIQUE,
    password_hash   VARCHAR(255) NOT NULL,
    full_name       VARCHAR(120) NOT NULL,
    email           VARCHAR(150) UNIQUE,
    role            ENUM('admin', 'ngo_user', 'researcher', 'viewer') NOT NULL DEFAULT 'ngo_user',
    is_active       BOOLEAN DEFAULT TRUE,
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    last_login_at   DATETIME NULL
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- districts
-- ------------------------------------------------------------
CREATE TABLE districts (
    district_id     INT AUTO_INCREMENT PRIMARY KEY,
    name            VARCHAR(100) NOT NULL UNIQUE,
    state           VARCHAR(100) NOT NULL DEFAULT 'Telangana',
    latitude        DECIMAL(9,6),
    longitude       DECIMAL(9,6),
    population      INT NULL,
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- schools
-- ------------------------------------------------------------
CREATE TABLE schools (
    school_id           INT AUTO_INCREMENT PRIMARY KEY,
    district_id         INT NOT NULL,
    name                VARCHAR(150) NOT NULL,
    school_type         ENUM('Government', 'Private', 'Aided', 'NGO-run') DEFAULT 'Government',
    village             VARCHAR(120),
    latitude            DECIMAL(9,6),
    longitude           DECIMAL(9,6),
    has_midday_meal     BOOLEAN DEFAULT TRUE,
    created_at          DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (district_id) REFERENCES districts(district_id) ON DELETE CASCADE,
    INDEX idx_schools_district (district_id)
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- families
-- ------------------------------------------------------------
CREATE TABLE families (
    family_id           INT AUTO_INCREMENT PRIMARY KEY,
    district_id         INT NOT NULL,
    village             VARCHAR(120) NOT NULL,
    family_size         SMALLINT NOT NULL DEFAULT 4,
    monthly_income       DECIMAL(10,2) NOT NULL DEFAULT 0,
    poverty_index        DECIMAL(5,2) NOT NULL DEFAULT 50,
    house_type           ENUM('Kutcha', 'Semi-Pucca', 'Pucca') DEFAULT 'Semi-Pucca',
    water_source         VARCHAR(60),
    has_electricity       BOOLEAN DEFAULT TRUE,
    has_internet          BOOLEAN DEFAULT FALSE,
    government_scheme    BOOLEAN DEFAULT FALSE,
    ngo_support           BOOLEAN DEFAULT FALSE,
    mother_education     VARCHAR(40),
    father_education     VARCHAR(40),
    parents_occupation   VARCHAR(80),
    migration_status     ENUM('Migrant', 'Non-Migrant') DEFAULT 'Non-Migrant',
    created_at            DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (district_id) REFERENCES districts(district_id) ON DELETE CASCADE,
    INDEX idx_families_district (district_id)
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- children
-- ------------------------------------------------------------
CREATE TABLE children (
    child_id             VARCHAR(20) PRIMARY KEY,
    family_id             INT NOT NULL,
    age                    TINYINT NOT NULL,
    gender                 ENUM('Male', 'Female', 'Other') NOT NULL,
    disability             BOOLEAN DEFAULT FALSE,
    health_status          ENUM('Poor', 'Fair', 'Good') DEFAULT 'Fair',
    nutrition_score        DECIMAL(5,2),
    education_score        DECIMAL(5,2),
    previous_employment    BOOLEAN DEFAULT FALSE,
    is_active               BOOLEAN DEFAULT TRUE,
    created_at              DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (family_id) REFERENCES families(family_id) ON DELETE CASCADE,
    INDEX idx_children_family (family_id),
    INDEX idx_children_age_gender (age, gender)
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- employment
-- ------------------------------------------------------------
CREATE TABLE employment (
    employment_id     INT AUTO_INCREMENT PRIMARY KEY,
    child_id          VARCHAR(20) NOT NULL,
    industry          VARCHAR(60) NOT NULL DEFAULT 'None',
    type_of_work      VARCHAR(60) DEFAULT 'Not Working',
    working_hours     DECIMAL(4,1) DEFAULT 0,
    is_hazardous      BOOLEAN DEFAULT FALSE,
    dropout           BOOLEAN DEFAULT FALSE,
    recorded_at       DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (child_id) REFERENCES children(child_id) ON DELETE CASCADE,
    INDEX idx_employment_child (child_id),
    INDEX idx_employment_industry (industry)
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- survey  (raw field-collected records; source of truth for scoring)
-- ------------------------------------------------------------
CREATE TABLE survey (
    survey_id               INT AUTO_INCREMENT PRIMARY KEY,
    child_id                 VARCHAR(20) NOT NULL,
    surveyor_id               INT NULL,
    school_id                 INT NULL,
    school_attendance_pct     DECIMAL(5,2),
    distance_to_school_km     DECIMAL(5,2),
    survey_date                DATE NOT NULL,
    notes                       TEXT,
    FOREIGN KEY (child_id) REFERENCES children(child_id) ON DELETE CASCADE,
    FOREIGN KEY (surveyor_id) REFERENCES users(user_id) ON DELETE SET NULL,
    FOREIGN KEY (school_id) REFERENCES schools(school_id) ON DELETE SET NULL,
    INDEX idx_survey_child (child_id),
    INDEX idx_survey_date (survey_date)
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- risk_scores  (computed risk score history per child)
-- ------------------------------------------------------------
CREATE TABLE risk_scores (
    score_id         INT AUTO_INCREMENT PRIMARY KEY,
    child_id          VARCHAR(20) NOT NULL,
    risk_score        DECIMAL(5,2) NOT NULL,
    risk_label        ENUM('Low', 'Medium', 'High', 'Critical') NOT NULL,
    model_version     VARCHAR(40) NOT NULL,
    computed_at        DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (child_id) REFERENCES children(child_id) ON DELETE CASCADE,
    INDEX idx_riskscores_child (child_id),
    INDEX idx_riskscores_label (risk_label)
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- predictions  (individual model inference log, incl. SHAP top factors)
-- ------------------------------------------------------------
CREATE TABLE predictions (
    prediction_id        INT AUTO_INCREMENT PRIMARY KEY,
    child_id              VARCHAR(20) NOT NULL,
    model_name             VARCHAR(60) NOT NULL,
    predicted_label        ENUM('Low', 'Medium', 'High', 'Critical') NOT NULL,
    probability             DECIMAL(5,4),
    top_factors             JSON NULL COMMENT 'Top SHAP-driven factors for this prediction',
    predicted_at             DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (child_id) REFERENCES children(child_id) ON DELETE CASCADE,
    INDEX idx_predictions_child (child_id)
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- alerts
-- ------------------------------------------------------------
CREATE TABLE alerts (
    alert_id         INT AUTO_INCREMENT PRIMARY KEY,
    child_id          VARCHAR(20) NOT NULL,
    alert_type         ENUM('High Risk Score', 'Low Attendance', 'Low Income',
                            'Excess Working Hours', 'Dropout Detected', 'Migration Detected') NOT NULL,
    severity            ENUM('Medium', 'High', 'Critical') NOT NULL DEFAULT 'Medium',
    message              VARCHAR(255) NOT NULL,
    status               ENUM('New', 'Reviewed', 'Resolved') NOT NULL DEFAULT 'New',
    created_at            DATETIME DEFAULT CURRENT_TIMESTAMP,
    resolved_at           DATETIME NULL,
    FOREIGN KEY (child_id) REFERENCES children(child_id) ON DELETE CASCADE,
    INDEX idx_alerts_child (child_id),
    INDEX idx_alerts_status (status)
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- activity_logs
-- ------------------------------------------------------------
CREATE TABLE activity_logs (
    log_id           INT AUTO_INCREMENT PRIMARY KEY,
    user_id           INT NULL,
    action             VARCHAR(100) NOT NULL,
    target_table       VARCHAR(60),
    target_id           VARCHAR(30),
    details             JSON NULL,
    created_at           DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE SET NULL,
    INDEX idx_activity_user (user_id),
    INDEX idx_activity_created (created_at)
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- Seed data: districts + one admin account
-- ------------------------------------------------------------
INSERT INTO districts (name, state, latitude, longitude) VALUES
('Hyderabad', 'Telangana', 17.38000, 78.49000),
('Rangareddy', 'Telangana', 17.20000, 78.30000),
('Warangal', 'Telangana', 17.98000, 79.60000),
('Nizamabad', 'Telangana', 18.67000, 78.10000),
('Karimnagar', 'Telangana', 18.44000, 79.13000),
('Khammam', 'Telangana', 17.25000, 80.15000),
('Nalgonda', 'Telangana', 17.05000, 79.27000),
('Adilabad', 'Telangana', 19.67000, 78.53000),
('Medak', 'Telangana', 18.05000, 78.26000),
('Mahbubnagar', 'Telangana', 16.74000, 77.99000);

-- Matches the stage-1 Flask hardcoded admin account (admin / admin123)
-- so the app and a real MySQL backend agree once the app is wired to it.
INSERT INTO users (username, password_hash, full_name, email, role)
VALUES ('admin', 'admin123', 'Admin', 'admin@clri-system.org', 'admin');

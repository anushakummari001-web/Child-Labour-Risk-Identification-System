"""
Generates a realistic synthetic child-labour-risk survey dataset.
15,000 rows across 10 Telangana districts, with feature correlations
deliberately built in so the downstream ML models have real signal to learn
(low income + low parental education + high working hours + migration
correlate with higher risk, etc.) rather than pure noise.
"""
import numpy as np
import pandas as pd

RNG = np.random.default_rng(42)
N = 15000

DISTRICTS = {
    "Hyderabad":   (17.38, 78.49),
    "Rangareddy":  (17.20, 78.30),
    "Warangal":    (17.98, 79.60),
    "Nizamabad":   (18.67, 78.10),
    "Karimnagar":  (18.44, 79.13),
    "Khammam":     (17.25, 80.15),
    "Nalgonda":    (17.05, 79.27),
    "Adilabad":    (19.67, 78.53),
    "Medak":       (18.05, 78.26),
    "Mahbubnagar": (16.74, 77.99),
}
DISTRICT_NAMES = list(DISTRICTS.keys())

EDU_LEVELS = ["Illiterate", "Primary", "Secondary", "Higher Secondary", "Graduate"]
EDU_WEIGHTS = [0.22, 0.28, 0.27, 0.15, 0.08]

OCCUPATIONS = ["Agricultural Labour", "Construction Worker", "Domestic Work",
               "Factory Worker", "Small Business", "Government Job", "Unemployed", "Skilled Trade"]
OCC_WEIGHTS = [0.24, 0.16, 0.10, 0.12, 0.14, 0.08, 0.09, 0.07]

INDUSTRIES = ["Agriculture", "Construction", "Textiles", "Brick Kiln", "Domestic Work",
              "Street Vending", "Mining", "Manufacturing", "None"]
INDUSTRY_WEIGHTS = [0.30, 0.13, 0.10, 0.08, 0.09, 0.08, 0.03, 0.07, 0.12]
HAZARDOUS_INDUSTRIES = {"Brick Kiln", "Mining", "Construction", "Textiles"}

HOUSE_TYPES = ["Kutcha", "Semi-Pucca", "Pucca"]
WATER_SOURCES = ["Open Well", "Hand Pump", "Piped Water", "Tanker Supply"]
HEALTH_STATUS = ["Poor", "Fair", "Good"]


def pick(values, weights, size):
    return RNG.choice(values, size=size, p=weights)


def clip(arr, lo, hi):
    return np.clip(arr, lo, hi)


def generate():
    df = pd.DataFrame()
    df["child_id"] = [f"CL{100000 + i}" for i in range(N)]
    df["age"] = RNG.integers(5, 18, N)
    df["gender"] = pick(["Male", "Female"], [0.52, 0.48], N)

    district_idx = RNG.integers(0, len(DISTRICT_NAMES), N)
    df["district"] = [DISTRICT_NAMES[i] for i in district_idx]
    df["village"] = [f"{DISTRICT_NAMES[i]} Village {RNG.integers(1, 40)}" for i in district_idx]

    lat_jitter = RNG.normal(0, 0.35, N)
    lon_jitter = RNG.normal(0, 0.35, N)
    df["latitude"] = [round(DISTRICTS[DISTRICT_NAMES[i]][0] + lat_jitter[k], 5) for k, i in enumerate(district_idx)]
    df["longitude"] = [round(DISTRICTS[DISTRICT_NAMES[i]][1] + lon_jitter[k], 5) for k, i in enumerate(district_idx)]

    df["mother_education"] = pick(EDU_LEVELS, EDU_WEIGHTS, N)
    df["father_education"] = pick(EDU_LEVELS, EDU_WEIGHTS, N)
    edu_rank = {e: r for r, e in enumerate(EDU_LEVELS)}
    df["parents_education_score"] = (
        df["mother_education"].map(edu_rank) + df["father_education"].map(edu_rank)
    )

    df["parents_occupation"] = pick(OCCUPATIONS, OCC_WEIGHTS, N)

    base_income = RNG.gamma(shape=3.2, scale=2200, size=N)
    edu_bonus = df["parents_education_score"] * 900
    df["monthly_income"] = clip(base_income + edu_bonus + RNG.normal(0, 1500, N), 1500, 60000).round(-1)

    df["family_size"] = clip(RNG.poisson(5, N), 2, 12)

    df["migration_status"] = pick(["Migrant", "Non-Migrant"], [0.18, 0.82], N)
    df["disability"] = pick(["Yes", "No"], [0.05, 0.95], N)
    df["government_scheme"] = pick(["Yes", "No"], [0.46, 0.54], N)
    df["ngo_support"] = pick(["Yes", "No"], [0.21, 0.79], N)

    df["distance_to_school_km"] = clip(RNG.exponential(2.2, N), 0.2, 15).round(1)

    income_z = (df["monthly_income"] - df["monthly_income"].mean()) / df["monthly_income"].std()
    edu_z = (df["parents_education_score"] - df["parents_education_score"].mean()) / df["parents_education_score"].std()
    dist_z = (df["distance_to_school_km"] - df["distance_to_school_km"].mean()) / df["distance_to_school_km"].std()
    migrant_penalty = (df["migration_status"] == "Migrant").astype(float)

    attendance_latent = (
        62 + income_z * 9 + edu_z * 8 - dist_z * 6 - migrant_penalty * 10 + RNG.normal(0, 9, N)
    )
    df["school_attendance_pct"] = clip(attendance_latent, 0, 100).round(1)
    df["dropout"] = np.where(df["school_attendance_pct"] < 35, "Yes", "No")

    working_latent = (
        14 - income_z * 3.5 - edu_z * 2.5 + dist_z * 1.5 + migrant_penalty * 3 + RNG.normal(0, 3, N)
    )
    df["working_hours_per_day"] = clip(working_latent, 0, 14).round(1)
    df.loc[df["working_hours_per_day"] < 1, "working_hours_per_day"] = 0

    is_working = df["working_hours_per_day"] > 1.5
    industry_choice = pick(INDUSTRIES, INDUSTRY_WEIGHTS, N)
    df["industry"] = np.where(is_working, industry_choice, "None")
    df["type_of_work"] = np.where(
        is_working,
        pick(["Full-time", "Part-time", "Seasonal"], [0.35, 0.4, 0.25], N),
        "Not Working",
    )
    df["previous_employment"] = np.where(
        (df["age"] > 10) & is_working, "Yes", pick(["Yes", "No"], [0.15, 0.85], N)
    )

    df["nutrition_score"] = clip(58 + income_z * 10 - migrant_penalty * 5 + RNG.normal(0, 10, N), 5, 100).round(1)
    df["health_status"] = np.select(
        [df["nutrition_score"] < 40, df["nutrition_score"] < 65],
        ["Poor", "Fair"], default="Good"
    )

    df["electricity"] = pick(["Yes", "No"], [0.78, 0.22], N)
    df["internet"] = pick(["Yes", "No"], [0.41, 0.59], N)
    df["house_type"] = pick(HOUSE_TYPES, [0.28, 0.42, 0.30], N)
    df["water_source"] = pick(WATER_SOURCES, [0.15, 0.30, 0.42, 0.13], N)

    poverty_latent = 55 - income_z * 18 + RNG.normal(0, 8, N)
    df["poverty_index"] = clip(poverty_latent, 0, 100).round(1)

    education_latent = 50 + edu_z * 12 + (df["school_attendance_pct"] - 60) * 0.35 + RNG.normal(0, 8, N)
    df["education_score"] = clip(education_latent, 0, 100).round(1)

    hazard_bonus = df["industry"].isin(HAZARDOUS_INDUSTRIES).astype(float) * 12

    risk = (
        0.24 * df["poverty_index"]
        + 0.18 * (100 - df["education_score"])
        + 0.16 * (100 - df["school_attendance_pct"])
        + 0.14 * (df["working_hours_per_day"] / 14 * 100)
        + 0.10 * hazard_bonus
        + 0.08 * migrant_penalty * 100
        + 0.06 * (df["government_scheme"] == "No").astype(float) * 100
        + 0.04 * (100 - df["nutrition_score"])
    )
    risk = risk / (0.24 + 0.18 + 0.16 + 0.14 + 0.10 + 0.08 + 0.06 + 0.04)
    risk = clip(risk + RNG.normal(0, 6, N), 0, 100)
    df["risk_score"] = risk.round(1)

    df["risk_label"] = pd.cut(
        df["risk_score"], bins=[-0.1, 30, 60, 80, 100],
        labels=["Low", "Medium", "High", "Critical"]
    )

    dupes = RNG.choice(df.index, size=120, replace=False)
    df = pd.concat([df, df.loc[dupes]], ignore_index=True)

    missing_cols = ["mother_education", "father_education", "nutrition_score", "distance_to_school_km"]
    for col in missing_cols:
        miss_idx = RNG.choice(df.index, size=int(len(df) * 0.02), replace=False)
        df.loc[miss_idx, col] = np.nan

    return df


if __name__ == "__main__":
    dataset = generate()
    dataset.to_csv("data/children_survey_raw.csv", index=False)
    print(f"Generated {len(dataset)} rows -> data/children_survey_raw.csv")
    print(dataset["risk_label"].value_counts())

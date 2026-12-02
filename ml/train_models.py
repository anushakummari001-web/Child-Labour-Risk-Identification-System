"""
CLRI System -- ML pipeline.

1. Loads the synthetic survey dataset
2. Cleans it (missing values, duplicates, outliers)
3. Engineers features
4. Trains and compares 9 classifiers on a binary "at-risk" target
   (High or Critical risk band = 1, else 0)
5. Selects the best model by ROC-AUC
6. Computes SHAP explanations (global + a handful of local examples)
7. Writes everything the dashboard needs to /reports and /data
"""

import json
import time
import warnings

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import shap
from sklearn.compose import ColumnTransformer
from sklearn.discriminant_analysis import StandardScaler
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (accuracy_score, confusion_matrix, f1_score,
                              precision_score, recall_score, roc_auc_score,
                              roc_curve)
from sklearn.model_selection import cross_val_score, train_test_split
from sklearn.naive_bayes import GaussianNB
from sklearn.neighbors import KNeighborsClassifier
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sklearn.svm import SVC
from sklearn.tree import DecisionTreeClassifier
from xgboost import XGBClassifier

warnings.filterwarnings("ignore")

RANDOM_STATE = 42


# ---------------------------------------------------------------
# 1. LOAD + CLEAN
# ---------------------------------------------------------------
def load_and_clean():
    df = pd.read_csv("data/children_survey_raw.csv")
    before = len(df)
    df = df.drop_duplicates(subset=["child_id"]).reset_index(drop=True)
    removed_dupes = before - len(df)

    # Outlier clipping on a couple of numeric fields prone to extreme values
    for col in ["monthly_income", "working_hours_per_day"]:
        lo, hi = df[col].quantile([0.01, 0.99])
        df[col] = df[col].clip(lo, hi)

    df.to_csv("data/children_survey_clean.csv", index=False)
    return df, removed_dupes


# ---------------------------------------------------------------
# 2. FEATURE ENGINEERING
# ---------------------------------------------------------------
NUMERIC_FEATURES = [
    "age", "monthly_income", "family_size", "distance_to_school_km",
    "school_attendance_pct", "working_hours_per_day", "nutrition_score",
    "poverty_index", "education_score", "parents_education_score",
    "income_per_capita", "attendance_gap",
]
CATEGORICAL_FEATURES = [
    "gender", "district", "mother_education", "father_education",
    "parents_occupation", "migration_status", "disability",
    "government_scheme", "ngo_support", "industry", "type_of_work",
    "health_status", "house_type", "water_source", "dropout",
    "previous_employment",
]


def engineer_features(df):
    df = df.copy()
    df["income_per_capita"] = df["monthly_income"] / df["family_size"].clip(lower=1)
    df["attendance_gap"] = 100 - df["school_attendance_pct"]
    df["at_risk"] = df["risk_label"].isin(["High", "Critical"]).astype(int)
    return df


def build_preprocessor():
    numeric_pipe = Pipeline([
        ("impute", SimpleImputer(strategy="median")),
        ("scale", StandardScaler()),
    ])
    categorical_pipe = Pipeline([
        ("impute", SimpleImputer(strategy="most_frequent")),
        ("onehot", OneHotEncoder(handle_unknown="ignore")),
    ])
    return ColumnTransformer([
        ("num", numeric_pipe, NUMERIC_FEATURES),
        ("cat", categorical_pipe, CATEGORICAL_FEATURES),
    ])


# ---------------------------------------------------------------
# 3. MODEL ZOO
# ---------------------------------------------------------------
def get_models():
    return {
        "Logistic Regression": LogisticRegression(max_iter=500, random_state=RANDOM_STATE),
        "Decision Tree": DecisionTreeClassifier(max_depth=8, random_state=RANDOM_STATE),
        "Random Forest": RandomForestClassifier(n_estimators=200, max_depth=12, random_state=RANDOM_STATE, n_jobs=-1),
        "Gradient Boosting": GradientBoostingClassifier(n_estimators=150, max_depth=3, random_state=RANDOM_STATE),
        "XGBoost": XGBClassifier(n_estimators=200, max_depth=5, learning_rate=0.1,
                                  eval_metric="logloss", random_state=RANDOM_STATE, n_jobs=-1),
        "SVM (RBF)": SVC(probability=True, random_state=RANDOM_STATE),
        "Naive Bayes": GaussianNB(),
        "KNN": KNeighborsClassifier(n_neighbors=15, n_jobs=-1),
        "Neural Network (MLP)": MLPClassifier(hidden_layer_sizes=(64, 32), max_iter=200,
                                               early_stopping=True, random_state=RANDOM_STATE),
    }


def main():
    t0 = time.time()
    df, removed_dupes = load_and_clean()
    df = engineer_features(df)
    print(f"Loaded {len(df)} rows after removing {removed_dupes} duplicates")

    X = df[NUMERIC_FEATURES + CATEGORICAL_FEATURES]
    y = df["at_risk"]

    X_train, X_test, y_train, y_test, idx_train, idx_test = train_test_split(
        X, y, df.index, test_size=0.2, random_state=RANDOM_STATE, stratify=y
    )

    preprocessor = build_preprocessor()
    X_train_t = preprocessor.fit_transform(X_train)
    X_test_t = preprocessor.transform(X_test)
    if hasattr(X_train_t, "toarray"):
        X_train_t = X_train_t.toarray()
        X_test_t = X_test_t.toarray()

    # SVM and KNN are trained on a bounded subsample so the whole
    # comparison finishes in reasonable time on a laptop-grade CPU.
    subsample_models = {"SVM (RBF)", "KNN"}
    sub_idx = np.random.RandomState(RANDOM_STATE).choice(len(X_train_t), size=min(3000, len(X_train_t)), replace=False)

    results = {}
    trained_models = {}
    for name, model in get_models().items():
        t_start = time.time()
        if name in subsample_models:
            model.fit(X_train_t[sub_idx], y_train.iloc[sub_idx])
        else:
            model.fit(X_train_t, y_train)

        preds = model.predict(X_test_t)
        proba = model.predict_proba(X_test_t)[:, 1] if hasattr(model, "predict_proba") else preds

        cv_scores = cross_val_score(
            model, X_train_t[sub_idx] if name in subsample_models else X_train_t,
            y_train.iloc[sub_idx] if name in subsample_models else y_train,
            cv=3, scoring="accuracy", n_jobs=-1 if name not in {"SVM (RBF)"} else None,
        )

        cm = confusion_matrix(y_test, preds)
        fpr, tpr, _ = roc_curve(y_test, proba)

        results[name] = {
            "accuracy": round(accuracy_score(y_test, preds), 4),
            "precision": round(precision_score(y_test, preds), 4),
            "recall": round(recall_score(y_test, preds), 4),
            "f1": round(f1_score(y_test, preds), 4),
            "roc_auc": round(roc_auc_score(y_test, proba), 4),
            "cv_accuracy_mean": round(cv_scores.mean(), 4),
            "cv_accuracy_std": round(cv_scores.std(), 4),
            "confusion_matrix": cm.tolist(),
            "roc_curve": {"fpr": fpr[::max(1, len(fpr)//40)].round(4).tolist(),
                          "tpr": tpr[::max(1, len(tpr)//40)].round(4).tolist()},
            "train_seconds": round(time.time() - t_start, 2),
        }
        trained_models[name] = model
        print(f"  {name:<22} acc={results[name]['accuracy']:.3f}  "
              f"auc={results[name]['roc_auc']:.3f}  ({results[name]['train_seconds']}s)")

    best_name = max(results, key=lambda n: results[n]["roc_auc"])
    best_model = trained_models[best_name]
    print(f"\nBest model: {best_name} (ROC-AUC {results[best_name]['roc_auc']})")

    joblib.dump({"model": best_model, "preprocessor": preprocessor,
                 "numeric_features": NUMERIC_FEATURES, "categorical_features": CATEGORICAL_FEATURES},
                "models/best_model.pkl")

    with open("reports/model_comparison.json", "w") as f:
        json.dump({"best_model": best_name, "results": results,
                    "trained_at": pd.Timestamp.now().isoformat(),
                    "train_rows": len(X_train), "test_rows": len(X_test)}, f, indent=2)

    # -------------------------------------------------------
    # SHAP -- global + a few local explanations, on the best model
    # -------------------------------------------------------
    feature_names = (
        NUMERIC_FEATURES +
        list(preprocessor.named_transformers_["cat"].named_steps["onehot"].get_feature_names_out(CATEGORICAL_FEATURES))
    )
    shap_sample_idx = np.random.RandomState(RANDOM_STATE).choice(len(X_test_t), size=min(300, len(X_test_t)), replace=False)
    X_shap = X_test_t[shap_sample_idx]

    def select_positive_class(sv):
        """Normalize SHAP output to a 2D (n_samples, n_features) array for the positive class,
        regardless of whether this SHAP version returns a list of per-class arrays or a
        single 3D (n_samples, n_features, n_classes) array."""
        if isinstance(sv, list):
            return np.asarray(sv[1] if len(sv) > 1 else sv[0])
        sv = np.asarray(sv)
        if sv.ndim == 3:
            return sv[:, :, 1] if sv.shape[-1] > 1 else sv[:, :, 0]
        return sv

    if best_name in ("Random Forest", "Gradient Boosting", "XGBoost", "Decision Tree"):
        explainer = shap.TreeExplainer(best_model)
        shap_values = explainer.shap_values(X_shap)
        sv = select_positive_class(shap_values)
    else:
        background = shap.kmeans(X_train_t, 30)
        explainer = shap.KernelExplainer(best_model.predict_proba, background)
        raw = explainer.shap_values(X_shap[:80], nsamples=100)
        sv = select_positive_class(raw)
        X_shap = X_shap[:80]

    mean_abs_shap = np.abs(sv).mean(axis=0)
    top_idx = np.argsort(mean_abs_shap)[::-1][:15]
    global_importance = [
        {"feature": feature_names[i], "mean_abs_shap": round(float(mean_abs_shap[i]), 4)}
        for i in top_idx
    ]

    plt.figure(figsize=(8, 6))
    shap.summary_plot(sv, X_shap, feature_names=feature_names, show=False, max_display=15)
    plt.tight_layout()
    plt.savefig("reports/shap_summary.png", dpi=140)
    plt.close()

    # A handful of local (per-child) explanations for the dashboard demo
    local_examples = []
    test_child_ids = df.loc[idx_test, "child_id"].values
    for k in range(min(6, len(X_shap))):
        row_shap = sv[k]
        top_local = np.argsort(np.abs(row_shap))[::-1][:5]
        local_examples.append({
            "child_id": str(test_child_ids[shap_sample_idx[k]]) if k < len(shap_sample_idx) else None,
            "top_factors": [
                {"feature": feature_names[i], "shap_value": round(float(row_shap[i]), 4)}
                for i in top_local
            ],
        })

    with open("reports/shap_explanations.json", "w") as f:
        json.dump({"global_importance": global_importance, "local_examples": local_examples}, f, indent=2)

    # -------------------------------------------------------
    # Score the FULL dataset with the best model -> risk_scores table
    # -------------------------------------------------------
    X_full_t = preprocessor.transform(df[NUMERIC_FEATURES + CATEGORICAL_FEATURES])
    if hasattr(X_full_t, "toarray"):
        X_full_t = X_full_t.toarray()
    model_proba = best_model.predict_proba(X_full_t)[:, 1]

    out = df[["child_id", "district", "village", "age", "gender", "risk_score", "risk_label"]].copy()
    out["model_at_risk_probability"] = model_proba.round(4)
    out.to_csv("data/risk_scores.csv", index=False)

    print(f"\nDone in {round(time.time() - t0, 1)}s. "
          f"Wrote models/best_model.pkl, reports/model_comparison.json, "
          f"reports/shap_summary.png, reports/shap_explanations.json, data/risk_scores.csv")


if __name__ == "__main__":
    main()

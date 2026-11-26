
import argparse
import json
import sys
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from pyspark.ml import Pipeline
from pyspark.ml.feature import Imputer, VectorAssembler, StandardScaler
from pyspark.ml.classification import LogisticRegression, RandomForestClassifier
from pyspark.ml.evaluation import BinaryClassificationEvaluator
from pyspark.ml.functions import vector_to_array


INPUT_DIR = Path("data/synthetic_split_01")
OUTPUT_DIR = Path("data/synthetic_baseline_01")
PLAYER_HOLDOUT_OUTPUT_DIR = Path(
    "data/synthetic_baseline_player_holdout_01"
)
PLAYER_HOLDOUT_RF_OUTPUT_DIR = Path(
    "data/synthetic_baseline_player_holdout_rf_01"
)

LABEL = "target_is_win"
SPLIT = "temporal_split"
PLAYER_SPLIT = "player_split"

PROTOCOL_TEMPORAL = "temporal"
PROTOCOL_PLAYER_HOLDOUT = "player_holdout_temporal"
MODEL_LOGISTIC_REGRESSION = "logistic_regression"
MODEL_RANDOM_FOREST = "random_forest"

RF_GRID = (
    {"candidate_id": "RF-1", "numTrees": 100, "maxDepth": 5},
    {"candidate_id": "RF-2", "numTrees": 100, "maxDepth": 10},
    {"candidate_id": "RF-3", "numTrees": 200, "maxDepth": 5},
    {"candidate_id": "RF-4", "numTrees": 200, "maxDepth": 10},
)
RF_FIXED_PARAMS = {
    "impurity": "gini",
    "featureSubsetStrategy": "auto",
    "maxBins": 32,
    "maxMemoryInMB": 256,
    "minInstancesPerNode": 1,
    "minInfoGain": 0.0,
    "minWeightFractionPerNode": 0.0,
    "subsamplingRate": 1.0,
    "bootstrap": True,
    "pruneTree": True,
    "cacheNodeIds": False,
    "checkpointInterval": 10,
    "leafCol": "",
    "seed": 42,
}

THRESHOLDS = [round(x * 0.05, 2) for x in range(1, 20)]


def calculate_metrics(predictions, threshold):
    scored = predictions.withColumn(
        "fraud_probability",
        vector_to_array(F.col("probability"))[1]
    ).withColumn(
        "predicted_label",
        (F.col("fraud_probability") >= F.lit(threshold)).cast("int")
    )

    counts = scored.agg(
        F.sum(
            F.when((F.col(LABEL) == 1) & (F.col("predicted_label") == 1), 1)
            .otherwise(0)
        ).alias("tp"),
        F.sum(
            F.when((F.col(LABEL) == 0) & (F.col("predicted_label") == 0), 1)
            .otherwise(0)
        ).alias("tn"),
        F.sum(
            F.when((F.col(LABEL) == 0) & (F.col("predicted_label") == 1), 1)
            .otherwise(0)
        ).alias("fp"),
        F.sum(
            F.when((F.col(LABEL) == 1) & (F.col("predicted_label") == 0), 1)
            .otherwise(0)
        ).alias("fn")
    ).first()

    tp = int(counts["tp"] or 0)
    tn = int(counts["tn"] or 0)
    fp = int(counts["fp"] or 0)
    fn = int(counts["fn"] or 0)

    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0

    f1 = (
        2 * precision * recall / (precision + recall)
        if precision + recall else 0.0
    )

    return {
        "threshold": threshold,
        "TP": tp,
        "TN": tn,
        "FP": fp,
        "FN": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1
    }


def summarize_split(frame):
    counts = frame.agg(
        F.count("*").alias("rows"),
        F.sum(F.when(F.col(LABEL) == 0, 1).otherwise(0)).alias("label_0"),
        F.sum(F.when(F.col(LABEL) == 1, 1).otherwise(0)).alias("label_1"),
        F.sum(F.when(F.col(LABEL).isNull(), 1).otherwise(0)).alias(
            "label_null"
        ),
    ).first()

    players = (
        frame.filter(
            F.col("source").isNotNull() & F.col("player_id").isNotNull()
        )
        .select("source", "player_id")
        .distinct()
        .count()
    )

    return {
        "rows": int(counts["rows"] or 0),
        "players": int(players),
        "label_counts": {
            "0": int(counts["label_0"] or 0),
            "1": int(counts["label_1"] or 0),
            "null": int(counts["label_null"] or 0),
        },
    }


def main(protocol=PROTOCOL_TEMPORAL, model_family=MODEL_LOGISTIC_REGRESSION):
    if model_family not in {MODEL_LOGISTIC_REGRESSION, MODEL_RANDOM_FOREST}:
        raise ValueError(f"Unsupported model family: {model_family}")
    if model_family == MODEL_RANDOM_FOREST and protocol != PROTOCOL_PLAYER_HOLDOUT:
        raise ValueError("Random Forest currently supports player_holdout_temporal only.")

    if model_family == MODEL_RANDOM_FOREST:
        output_dir = PLAYER_HOLDOUT_RF_OUTPUT_DIR
    elif protocol == PROTOCOL_TEMPORAL:
        output_dir = OUTPUT_DIR
    elif protocol == PROTOCOL_PLAYER_HOLDOUT:
        output_dir = PLAYER_HOLDOUT_OUTPUT_DIR
    else:
        raise ValueError(f"Unsupported protocol: {protocol}")

    if not INPUT_DIR.exists():
        raise FileNotFoundError(f"Input not found: {INPUT_DIR}")

    if output_dir.exists():
        raise FileExistsError(
            f"Output already exists: {output_dir}. "
            "Do not overwrite existing experiment artifacts."
        )

    manifest_path = INPUT_DIR / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    if not manifest.get("ready_for_binary_model_evaluation"):
        raise ValueError("Split manifest is not ready for binary evaluation.")

    feature_cols = manifest["predictor_columns"]

    if protocol == PROTOCOL_PLAYER_HOLDOUT:
        required = feature_cols + [LABEL, SPLIT, PLAYER_SPLIT, "source", "player_id"]
    else:
        required = feature_cols + [LABEL, SPLIT]

    spark = (
        SparkSession.builder
        .master("local[1]")
        .appName("WordFlowBaselineLogisticRegression")
        .config("spark.pyspark.python", sys.executable)
        .config("spark.pyspark.driver.python", sys.executable)
        .getOrCreate()
    )

    spark.sparkContext.setLogLevel("WARN")

    try:
        data_path = INPUT_DIR / "training_data"
        df = spark.read.parquet(str(data_path))

        missing = [c for c in required if c not in df.columns]

        if missing:
            raise ValueError(f"Missing columns: {missing}")

        if protocol == PROTOCOL_TEMPORAL:
            # Keep the existing temporal train/validation selection.
            df = df.filter(F.col(SPLIT).isin("train", "validation", "test"))
            train_selected = df.filter(F.col(SPLIT) == "train")
            validation_selected = df.filter(F.col(SPLIT) == "validation")
            split_summary = None
        else:
            train_selected = df.filter(
                (F.col(SPLIT) == "train")
                & F.col(PLAYER_SPLIT).isin("train", "validation")
            )
            validation_selected = df.filter(
                (F.col(SPLIT) == "validation")
                & (F.col(PLAYER_SPLIT) == "test")
            )

            for name, selected in (
                ("train", train_selected),
                ("validation", validation_selected),
            ):
                if selected.filter(
                    F.col("source").isNull() | F.col("player_id").isNull()
                ).limit(1).count():
                    raise ValueError(
                        f"{name.capitalize()} contains a null player key."
                    )

            train_players = train_selected.select(
                "source", "player_id"
            ).distinct()
            validation_players = validation_selected.select(
                "source", "player_id"
            ).distinct()
            if train_players.join(
                validation_players, ["source", "player_id"], "inner"
            ).limit(1).count():
                raise ValueError("Train and validation players overlap.")

            split_summary = {
                "train": summarize_split(train_selected),
                "validation": summarize_split(validation_selected),
            }

        # Record selected split counts before excluding rows with null labels.
        train = train_selected.filter(F.col(LABEL).isNotNull())
        validation = validation_selected.filter(F.col(LABEL).isNotNull())

        rf_train_players = None
        rf_validation_players = None
        if model_family == MODEL_RANDOM_FOREST:
            rf_train_players = train.select("source", "player_id").distinct().count()
            rf_validation_players = validation.select("source", "player_id").distinct().count()

        train_count = train.count()
        validation_count = validation.count()

        if train_count == 0 or validation_count == 0:
            raise ValueError("Train or Validation is empty.")

        if train.select(LABEL).distinct().count() != 2:
            raise ValueError("Train must contain both classes 0 and 1.")

        if validation.select(LABEL).distinct().count() != 2:
            raise ValueError("Validation must contain both classes 0 and 1.")

        # Screen all-null predictors using only this protocol's training rows.
        train_numeric = train.select(
            *[
                F.col(c).cast("double").alias(c)
                for c in feature_cols
            ]
        )

        # Loại feature hoàn toàn rỗng, nếu có.
        null_exprs = [
            F.sum(
                F.when(
                    F.col(c).isNull() | F.isnan(F.col(c)),
                    1
                ).otherwise(0)
            ).alias(c)
            for c in feature_cols
        ]

        null_counts = train_numeric.agg(*null_exprs).first().asDict()

        usable_features = [
            c for c in feature_cols
            if null_counts[c] < train_count
        ]

        excluded_features = [
            c for c in feature_cols
            if c not in usable_features
        ]

        if not usable_features:
            raise ValueError("No usable predictor features.")

        # Cast only the selected predictors for the two model input frames.
        train = train.select(
            LABEL,
            *[
                F.col(c).cast("double").alias(c)
                for c in usable_features
            ]
        )
        validation = validation.select(
            LABEL,
            *[
                F.col(c).cast("double").alias(c)
                for c in usable_features
            ]
        )

        # Imputer chỉ được fit trên Train.
        imputed_cols = [f"{c}__imputed" for c in usable_features]

        imputer = Imputer(
            strategy="median",
            inputCols=usable_features,
            outputCols=imputed_cols
        )

        assembler = VectorAssembler(
            inputCols=imputed_cols,
            outputCol="raw_features",
            handleInvalid="error"
        )

        scaler = StandardScaler(
            inputCol="raw_features",
            outputCol="features",
            withMean=False,
            withStd=True
        )

        print("===== TRAINING =====")
        print("Train rows:", train_count)
        print("Validation rows:", validation_count)
        print("Original features:", len(feature_cols))
        print("Usable features:", len(usable_features))
        print("Excluded all-null features:", excluded_features)

        # Fit toàn bộ preprocessing và model trên Train.
        pr_evaluator = BinaryClassificationEvaluator(
            labelCol=LABEL,
            rawPredictionCol="rawPrediction",
            metricName="areaUnderPR"
        )

        roc_evaluator = BinaryClassificationEvaluator(
            labelCol=LABEL,
            rawPredictionCol="rawPrediction",
            metricName="areaUnderROC"
        )

        rf_grid_results = []
        selected_rf_config = None
        if model_family == MODEL_LOGISTIC_REGRESSION:
            lr = LogisticRegression(
                featuresCol="features",
                labelCol=LABEL,
                maxIter=100,
                regParam=0.01,
                elasticNetParam=0.0
            )

            pipeline = Pipeline(
                stages=[imputer, assembler, scaler, lr]
            )
            fitted_model = pipeline.fit(train)
        else:
            candidates = []
            for grid_index, grid_config in enumerate(RF_GRID):
                candidate_imputer = Imputer(
                    strategy="median",
                    inputCols=usable_features,
                    outputCols=imputed_cols,
                )
                candidate_assembler = VectorAssembler(
                    inputCols=imputed_cols,
                    outputCol="raw_features",
                    handleInvalid="error",
                )
                candidate_scaler = StandardScaler(
                    inputCol="raw_features",
                    outputCol="features",
                    withMean=False,
                    withStd=True,
                )
                forest = RandomForestClassifier(
                    featuresCol="features",
                    labelCol=LABEL,
                    predictionCol="prediction",
                    probabilityCol="probability",
                    rawPredictionCol="rawPrediction",
                    numTrees=grid_config["numTrees"],
                    maxDepth=grid_config["maxDepth"],
                    **RF_FIXED_PARAMS,
                )
                candidate_pipeline = Pipeline(
                    stages=[candidate_imputer, candidate_assembler, candidate_scaler, forest]
                )
                candidate_model = candidate_pipeline.fit(train)
                candidate_predictions = candidate_model.transform(validation)
                candidate_pr_auc = pr_evaluator.evaluate(candidate_predictions)
                candidate_roc_auc = roc_evaluator.evaluate(candidate_predictions)
                candidate_record = {
                    **grid_config,
                    **RF_FIXED_PARAMS,
                    "validation_PR_AUC": candidate_pr_auc,
                    "validation_ROC_AUC": candidate_roc_auc,
                }
                rf_grid_results.append(candidate_record)
                candidates.append((candidate_pr_auc, grid_config["maxDepth"], grid_config["numTrees"], grid_index, candidate_model, candidate_record))

            # Primary: highest Validation PR-AUC. Exact ties prefer shallower
            # depth, then fewer trees, then the earlier fixed grid entry.
            _, _, _, _, fitted_model, selected_rf_config = max(
                candidates,
                key=lambda item: (item[0], -item[1], -item[2], -item[3]),
            )

        print("===== VALIDATION =====")
        validation_predictions = fitted_model.transform(validation)

        pr_auc = pr_evaluator.evaluate(validation_predictions)
        roc_auc = roc_evaluator.evaluate(validation_predictions)

        # Đánh giá threshold mặc định.
        default_metrics = calculate_metrics(
            validation_predictions, 0.5
        )

        # Chọn threshold có F1 cao nhất trên Validation.
        candidates = [
            calculate_metrics(validation_predictions, t)
            for t in THRESHOLDS
        ]

        best_metrics = max(
            candidates,
            key=lambda x: (
                x["f1"],
                x["precision"],
                x["threshold"]
            )
        )

        results = {
            "experiment": "logistic_regression_baseline_v1",
            "source": manifest["source"],
            "label": LABEL,
            "split_strategy": "temporal_split",
            "train_rows": train_count,
            "validation_rows": validation_count,
            "original_feature_count": len(feature_cols),
            "used_feature_count": len(usable_features),
            "excluded_all_null_features": excluded_features,
            "preprocessing": {
                "imputer": "median",
                "scaler": "StandardScaler",
                "fit_on": "train_only"
            },
            "model": {
                "algorithm": "LogisticRegression",
                "maxIter": 100,
                "regParam": 0.01,
                "elasticNetParam": 0.0
            },
            "validation": {
                "PR_AUC": pr_auc,
                "ROC_AUC": roc_auc,
                "threshold_0_5": default_metrics,
                "best_threshold": best_metrics
            },
            "test_evaluated": False,
            "input_manifest_sha256": manifest["output_sha256"]
        }

        if model_family == MODEL_RANDOM_FOREST:
            results["experiment"] = "random_forest_player_holdout_v1"
            results["model_family"] = MODEL_RANDOM_FOREST
            results["model"] = {
                "algorithm": "RandomForestClassifier",
                "selected_configuration": selected_rf_config,
                "grid_selection_metric": "validation_PR_AUC",
                "grid_tie_break": "shallower_maxDepth_then_fewer_numTrees_then_grid_order",
            }
            results["validation"]["random_forest_grid"] = rf_grid_results

        metadata = None
        if protocol == PROTOCOL_PLAYER_HOLDOUT:
            results["protocol"] = PROTOCOL_PLAYER_HOLDOUT
            results["split_strategy"] = PROTOCOL_PLAYER_HOLDOUT
            results["split_summary"] = split_summary
            results["threshold"] = {
                "value": best_metrics["threshold"],
                "selected_on": "validation",
                "selection_metric": "f1",
            }
            metadata = {
                "protocol": PROTOCOL_PLAYER_HOLDOUT,
                "split_strategy": PROTOCOL_PLAYER_HOLDOUT,
                "input_manifest_sha256": manifest["output_sha256"],
                "splits": {
                    "train": {
                        **split_summary["train"],
                        "rows_used_for_model": train_count,
                    },
                    "validation": {
                        **split_summary["validation"],
                        "rows_used_for_model": validation_count,
                    },
                },
                "original_feature_count": len(feature_cols),
                "used_feature_count": len(usable_features),
                "excluded_all_null_features": excluded_features,
                "preprocessing": {
                    "imputer": "median",
                    "imputer_fit_on": "train_only",
                    "assembler": "VectorAssembler",
                    "scaler": "StandardScaler",
                    "scaler_withMean": False,
                    "scaler_withStd": True,
                    "fit_on": "train_only",
                },
                "model": {
                    "algorithm": "LogisticRegression",
                    "maxIter": 100,
                    "regParam": 0.01,
                    "elasticNetParam": 0.0,
                },
                "threshold": {
                    "value": best_metrics["threshold"],
                    "metric": "f1",
                    "selected_from": "validation",
                    "selection": "maximum",
                },
            }
            if model_family == MODEL_RANDOM_FOREST:
                metadata["model_family"] = MODEL_RANDOM_FOREST
                metadata["model"] = {
                    "algorithm": "RandomForestClassifier",
                    "predictionCol": "prediction",
                    "featuresCol": "features",
                    "labelCol": LABEL,
                    "probabilityCol": "probability",
                    "rawPredictionCol": "rawPrediction",
                    "selected_configuration": selected_rf_config,
                    "fixed_parameters": RF_FIXED_PARAMS,
                }
                metadata.update(
                    {
                        "predictor_columns": usable_features,
                        "original_predictor_columns": feature_cols,
                        "train_rows": train_count,
                        "validation_rows": validation_count,
                        "train_players": rf_train_players,
                        "validation_players": rf_validation_players,
                        "grid": [
                            {**config, **RF_FIXED_PARAMS}
                            for config in RF_GRID
                        ],
                        "grid_results": rf_grid_results,
                        "selected_configuration": selected_rf_config,
                        "selected_validation_PR_AUC": pr_auc,
                        "selection_criterion": "maximum_validation_PR_AUC",
                        "tie_break_rule": "higher_PR_AUC_then_shallower_maxDepth_then_fewer_numTrees_then_grid_order",
                        "threshold_selection": {
                            "value": best_metrics["threshold"],
                            "selected_from": "validation",
                            "metric": "f1",
                            "selection": "maximum_f1_then_precision_then_higher_threshold",
                        },
                        "rf_fixed_parameters": RF_FIXED_PARAMS,
                    }
                )

        output_dir.mkdir(parents=True, exist_ok=False)

        model_path = output_dir / "model"
        fitted_model.write().save(str(model_path))

        metrics_path = output_dir / "metrics.json"
        metrics_path.write_text(
            json.dumps(results, indent=2, ensure_ascii=False),
            encoding="utf-8"
        )
        if metadata is not None:
            metadata_path = output_dir / "metadata.json"
            metadata_path.write_text(
                json.dumps(metadata, indent=2, ensure_ascii=False),
                encoding="utf-8"
            )

        print("===== VALIDATION RESULTS =====")
        print(json.dumps(results["validation"], indent=2))

        print("===== SAVED =====")
        print("Model:", model_path)
        print("Metrics:", metrics_path)
        if metadata is not None:
            print("Metadata:", metadata_path)
        print("TEST WAS NOT USED.")

    finally:
        spark.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--protocol",
        choices=[PROTOCOL_TEMPORAL, PROTOCOL_PLAYER_HOLDOUT],
        default=PROTOCOL_TEMPORAL,
    )
    parser.add_argument(
        "--model-family",
        choices=[MODEL_LOGISTIC_REGRESSION, MODEL_RANDOM_FOREST],
        default=MODEL_LOGISTIC_REGRESSION,
    )
    arguments = parser.parse_args()
    main(arguments.protocol, arguments.model_family)

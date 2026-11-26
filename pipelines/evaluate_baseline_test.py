
import json
import argparse
import sys
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from pyspark.ml import PipelineModel
from pyspark.ml.evaluation import BinaryClassificationEvaluator
from pyspark.ml.functions import vector_to_array


INPUT_DIR = Path("data/synthetic_split_01")
MODEL_DIR = Path("data/synthetic_baseline_01/model")
METRICS_PATH = Path("data/synthetic_baseline_01/metrics.json")
OUTPUT_PATH = Path("data/synthetic_baseline_01/test_metrics.json")
PLAYER_HOLDOUT_MODEL_DIR = Path("data/synthetic_baseline_player_holdout_01/model")
PLAYER_HOLDOUT_METRICS_PATH = Path("data/synthetic_baseline_player_holdout_01/metrics.json")
PLAYER_HOLDOUT_METADATA_PATH = Path("data/synthetic_baseline_player_holdout_01/metadata.json")
PLAYER_HOLDOUT_OUTPUT_PATH = Path("data/synthetic_baseline_player_holdout_01/test_metrics.json")
PLAYER_HOLDOUT_RF_MODEL_DIR = Path("data/synthetic_baseline_player_holdout_rf_01/model")
PLAYER_HOLDOUT_RF_METRICS_PATH = Path("data/synthetic_baseline_player_holdout_rf_01/metrics.json")
PLAYER_HOLDOUT_RF_METADATA_PATH = Path("data/synthetic_baseline_player_holdout_rf_01/metadata.json")
PLAYER_HOLDOUT_RF_OUTPUT_PATH = Path("data/synthetic_baseline_player_holdout_rf_01/test_metrics.json")

LABEL = "target_is_win"
SPLIT = "temporal_split"
PLAYER_SPLIT = "player_split"
PLAYER_KEY = ("source", "player_id")
PROTOCOL_TEMPORAL = "temporal"
PROTOCOL_PLAYER_HOLDOUT = "player_holdout_temporal"
MODEL_LOGISTIC_REGRESSION = "logistic_regression"
MODEL_RANDOM_FOREST = "random_forest"


def calculate_metrics(predictions, threshold):
    scored = predictions.withColumn(
        "positive_probability",
        vector_to_array(F.col("probability"))[1]
    ).withColumn(
        "predicted_label",
        (F.col("positive_probability") >= F.lit(threshold)).cast("int")
    )

    counts = scored.agg(
        F.sum(
            F.when(
                (F.col(LABEL) == 1) & (F.col("predicted_label") == 1), 1
            ).otherwise(0)
        ).alias("tp"),
        F.sum(
            F.when(
                (F.col(LABEL) == 0) & (F.col("predicted_label") == 0), 1
            ).otherwise(0)
        ).alias("tn"),
        F.sum(
            F.when(
                (F.col(LABEL) == 0) & (F.col("predicted_label") == 1), 1
            ).otherwise(0)
        ).alias("fp"),
        F.sum(
            F.when(
                (F.col(LABEL) == 1) & (F.col("predicted_label") == 0), 1
            ).otherwise(0)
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


def _player_keys(frame, temporal_split):
    filtered = frame.filter(
        (F.col(SPLIT) == temporal_split) & (F.col(PLAYER_SPLIT) == "test")
    )
    if filtered.filter(F.col("source").isNull() | F.col("player_id").isNull()).limit(1).count():
        raise ValueError(f"{temporal_split} holdout contains a null player key")
    return {
        (row["source"], row["player_id"])
        for row in filtered.select(*PLAYER_KEY).distinct().collect()
    }


def _select_protocol(protocol, model_family):
    if model_family not in {MODEL_LOGISTIC_REGRESSION, MODEL_RANDOM_FOREST}:
        raise ValueError(f"Unsupported model family: {model_family}")
    if model_family == MODEL_RANDOM_FOREST and protocol != PROTOCOL_PLAYER_HOLDOUT:
        raise ValueError("Random Forest evaluation supports player_holdout_temporal only.")
    if protocol == PROTOCOL_TEMPORAL:
        return MODEL_DIR, METRICS_PATH, None, OUTPUT_PATH
    if protocol == PROTOCOL_PLAYER_HOLDOUT:
        if model_family == MODEL_RANDOM_FOREST:
            return (
                PLAYER_HOLDOUT_RF_MODEL_DIR,
                PLAYER_HOLDOUT_RF_METRICS_PATH,
                PLAYER_HOLDOUT_RF_METADATA_PATH,
                PLAYER_HOLDOUT_RF_OUTPUT_PATH,
            )
        return (
            PLAYER_HOLDOUT_MODEL_DIR,
            PLAYER_HOLDOUT_METRICS_PATH,
            PLAYER_HOLDOUT_METADATA_PATH,
            PLAYER_HOLDOUT_OUTPUT_PATH,
        )
    raise ValueError(f"Unsupported evaluation protocol: {protocol}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Evaluate a baseline model on its reserved Test split.")
    parser.add_argument(
        "--protocol",
        choices=(PROTOCOL_TEMPORAL, PROTOCOL_PLAYER_HOLDOUT),
        default=PROTOCOL_TEMPORAL,
    )
    parser.add_argument(
        "--model-family",
        choices=(MODEL_LOGISTIC_REGRESSION, MODEL_RANDOM_FOREST),
        default=MODEL_LOGISTIC_REGRESSION,
    )
    args = parser.parse_args(argv)
    protocol = args.protocol
    model_family = args.model_family
    model_dir, metrics_path, metadata_path, output_path = _select_protocol(protocol, model_family)

    if not INPUT_DIR.exists():
        raise FileNotFoundError(f"Input not found: {INPUT_DIR}")

    if not model_dir.exists():
        raise FileNotFoundError(f"Model not found: {model_dir}")

    if not metrics_path.exists():
        raise FileNotFoundError(f"Metrics not found: {metrics_path}")

    if metadata_path is not None and not metadata_path.exists():
        raise FileNotFoundError(f"Metadata not found: {metadata_path}")

    if output_path.exists():
        raise FileExistsError(
            f"Test result already exists: {output_path}. "
            "Do not overwrite existing results."
        )

    manifest = json.loads(
        (INPUT_DIR / "manifest.json").read_text(encoding="utf-8")
    )

    validation_results = json.loads(metrics_path.read_text(encoding="utf-8"))

    if (
        validation_results["input_manifest_sha256"]
        != manifest["output_sha256"]
    ):
        raise ValueError("Split manifest does not match baseline metrics.")

    metadata = None
    if protocol == PROTOCOL_PLAYER_HOLDOUT:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        if metadata.get("protocol") != PROTOCOL_PLAYER_HOLDOUT:
            raise ValueError("Player-holdout metadata protocol is invalid.")
        if model_family == MODEL_RANDOM_FOREST and metadata.get("model_family") != MODEL_RANDOM_FOREST:
            raise ValueError("Player-holdout metadata model family is not random_forest.")
        if metadata.get("input_manifest_sha256") != manifest.get("output_sha256"):
            raise ValueError("Player-holdout metadata does not match the input split manifest.")
        threshold_info = metadata.get("threshold")
        if not isinstance(threshold_info, dict) or threshold_info.get("selected_from") != "validation":
            raise ValueError("Player-holdout metadata must contain a Validation-selected threshold.")
        threshold = threshold_info.get("value")
        if not isinstance(threshold, (int, float)) or not 0.0 <= threshold <= 1.0:
            raise ValueError("Player-holdout Validation threshold is invalid.")
    else:
        # Preserve the original temporal protocol threshold source and behavior.
        threshold = validation_results["validation"]["best_threshold"]["threshold"]

    spark = (
        SparkSession.builder
        .master("local[1]")
        .appName("WordFlowBaselineTestEvaluation")
        .config("spark.pyspark.python", sys.executable)
        .config("spark.pyspark.driver.python", sys.executable)
        .getOrCreate()
    )

    spark.sparkContext.setLogLevel("WARN")

    try:
        df = spark.read.parquet(str(INPUT_DIR / "training_data"))

        if protocol == PROTOCOL_PLAYER_HOLDOUT:
            missing_columns = {SPLIT, PLAYER_SPLIT, LABEL, *PLAYER_KEY} - set(df.columns)
            if missing_columns:
                raise ValueError(f"Player-holdout input is missing required columns: {sorted(missing_columns)}")

            validation_keys = _player_keys(df, "validation")
            test_keys = _player_keys(df, "test")
            train_keys = {
                (row["source"], row["player_id"])
                for row in df.filter(
                    (F.col(SPLIT) == "train")
                    & F.col(PLAYER_SPLIT).isin("train", "validation")
                )
                .select(*PLAYER_KEY)
                .distinct()
                .collect()
            }
            if validation_keys != test_keys:
                raise ValueError("Validation and Test holdout player sets do not match.")
            if len(test_keys) != 10:
                raise ValueError(f"Expected exactly 10 holdout players; found {len(test_keys)}.")
            if train_keys & test_keys:
                raise ValueError("Train and player-holdout sets overlap.")

            test = df.filter(
                (F.col(SPLIT) == "test")
                & (F.col(PLAYER_SPLIT) == "test")
                & F.col(LABEL).isNotNull()
            )
            test_player_count = len(test_keys)
        else:
            # Keep the original temporal-only filter unchanged.
            test = df.filter(
                (F.col(SPLIT) == "test") & F.col(LABEL).isNotNull()
            )
            test_player_count = None

        test_count = test.count()

        if test_count == 0:
            raise ValueError("Test dataset is empty.")

        if test.select(LABEL).distinct().count() != 2:
            raise ValueError("Test must contain both classes 0 and 1.")

        model = PipelineModel.load(str(model_dir))

        print("===== TEST EVALUATION =====")
        print("Test rows:", test_count)
        print("Threshold from Validation:", threshold)
        if protocol == PROTOCOL_PLAYER_HOLDOUT:
            print("Test holdout players:", test_player_count)

        feature_cols = manifest["predictor_columns"]

        test_numeric = test

        for col_name in feature_cols:
            test_numeric = test_numeric.withColumn(
                col_name,
                F.col(col_name).cast("double")
            )

        predictions = model.transform(test_numeric)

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

        results = {
            "experiment": (
                "random_forest_player_holdout_v1"
                if model_family == MODEL_RANDOM_FOREST
                else "logistic_regression_baseline_v1"
            ),
            "source": manifest["source"],
            "evaluation_split": "test",
            "test_rows": test_count,
            "threshold": threshold,
            "PR_AUC": pr_evaluator.evaluate(predictions),
            "ROC_AUC": roc_evaluator.evaluate(predictions),
            "classification_metrics": calculate_metrics(
                predictions, threshold
            ),
            "threshold_source": "validation_best_threshold",
            "model_retrained": False,
            "input_manifest_sha256": manifest["output_sha256"]
        }
        if protocol == PROTOCOL_PLAYER_HOLDOUT:
            results["protocol"] = protocol
            results["test_players"] = test_player_count
        if model_family == MODEL_RANDOM_FOREST:
            results["model_family"] = MODEL_RANDOM_FOREST

        output_path.write_text(
            json.dumps(results, indent=2, ensure_ascii=False),
            encoding="utf-8"
        )

        print("===== TEST RESULTS =====")
        print(json.dumps(results, indent=2, ensure_ascii=False))

        print("===== SAVED =====")
        print("Metrics:", output_path)

    finally:
        spark.stop()


if __name__ == "__main__":
    main()

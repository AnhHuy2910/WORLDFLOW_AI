import pytest
from pyspark.sql import functions as F, Window

from pipelines.generate_synthetic import generate
from test_history_features import spark


pytestmark=pytest.mark.spark


def test_synthetic_is_reproducible_and_consistent(spark,tmp_path):
    first=generate(spark,3,5,42,tmp_path/'first')
    second=generate(spark,3,5,42,tmp_path/'second')
    assert first['tables']==second['tables']
    assert first['tables']['games']['rows']==15
    games=spark.read.parquet(str(tmp_path/'first'/'games.parquet'))
    guesses=spark.read.parquet(str(tmp_path/'first'/'guesses'))
    assert games.filter("source<>'synthetic' OR player_id NOT LIKE 'syn_%' OR guess_count>6").count()==0
    assert guesses.filter('guess_index>6 OR elapsed_ms<0').count()==0
    assert guesses.join(games,'game_id').filter(F.col('created_at')>F.col('ended_at')).count()==0
    wallet=spark.read.parquet(str(tmp_path/'first'/'wallet'))
    balances=wallet.withColumn('balance',F.sum('amount').over(Window.partitionBy('player_id').orderBy('created_at','game_id','amount')))
    assert balances.filter('balance<0').count()==0
    events=spark.read.parquet(str(tmp_path/'first'/'events'))
    assert events.groupBy('event_id').count().filter('count>1').count()==0
    with pytest.raises(FileExistsError):
        generate(spark,3,5,42,tmp_path/'first')

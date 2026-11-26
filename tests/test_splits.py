from datetime import datetime, timezone

import pytest
from pyspark.sql import functions as F

from pipelines.build_features import split_features
from test_history_features import spark


pytestmark=pytest.mark.spark


def test_temporal_label_purge_and_stable_player_holdout(spark,tmp_path):
    path=tmp_path/'features.csv'
    path.write_text('source,player_id,target_game_id,target_started_at,target_ended_at,target_is_win,target_puzzle_release_date\n'
        'real,p1,1,2026-10-25T08:00:00Z,2026-10-25T08:10:00Z,1,\n'
        'real,p1,2,2026-10-25T08:50:00Z,2026-10-25T09:10:00Z,0,\n'
        'real,p1,3,2026-10-25T09:00:00Z,2026-10-25T09:10:00Z,1,\n'
        'real,p1,4,2026-10-25T09:50:00Z,2026-10-25T10:10:00Z,0,\n'
        'real,p2,5,2026-10-25T10:00:00Z,2026-10-25T10:10:00Z,1,\n'
        'real,p2,6,2026-10-25T08:00:00Z,,,\n'
        'real,p2,7,2026-10-26T08:00:00Z,2026-10-26T08:10:00Z,1,\n',encoding='utf-8')
    frame=spark.read.schema('source string,player_id string,target_game_id string,target_started_at timestamp,target_ended_at timestamp,target_is_win int,target_puzzle_release_date date').option('header',True).csv(str(path))
    train=datetime(2026,10,25,9,tzinfo=timezone.utc)
    validation=datetime(2026,10,25,10,tzinfo=timezone.utc)
    as_of=datetime(2026,10,25,11,tzinfo=timezone.utc)
    result=split_features(frame,train,validation,as_of)
    rows={row.target_game_id:row.temporal_split for row in result.collect()}
    assert rows=={'1':'train','2':'purged','3':'validation','4':'purged','5':'test','6':'unlabeled','7':'after_as_of'}
    assert result.groupBy('player_id').agg(F.countDistinct('player_split').alias('n')).filter('n>1').count()==0
    assert result.select('player_split').collect()==split_features(frame.withColumn('target_is_win',F.lit(0)),train,validation,as_of).select('player_split').collect()
    with pytest.raises(ValueError,match='Require'):
        split_features(frame,validation,train,as_of)

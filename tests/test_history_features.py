from datetime import datetime, timedelta, timezone

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from pipelines.build_features import WORD_FLOW_SCHEMA, PREDICTORS, clean_wordflow, public_features, quality_features, spark_session, wordflow_features
from pipelines.export_wordflow import GAME_SCHEMA


@pytest.fixture(scope='module')
def spark():
    session = spark_session()
    session.sparkContext.setLogLevel('ERROR')
    yield session
    session.stop()


pytestmark = pytest.mark.spark
AS_OF = datetime(2026,10,25,tzinfo=timezone.utc)


def fixture_frame(spark,tmp_path,change_last=False):
    start = AS_OF-timedelta(days=2)
    rows=[]
    def game(player,i,status,minute,end_minute,guesses):
        rows.append({'source':'real','player_id':f'00000000-0000-0000-0000-{player:012d}',
                     'game_id':f'{player}-{i:02d}','status':status,'difficulty':3,
                     'started_at':start+timedelta(minutes=minute),
                     'ended_at':start+timedelta(minutes=end_minute) if end_minute is not None else None,
                     'guess_count':guesses,'hint_count':0,'elapsed_capped':False,'policy_version':'fixed-v1'})
    for i in range(1,22):
        win = i<=10 or (i==21 and not change_last)
        game(1,i,'won' if win else 'lost',i*10,i*10+5,2 if win else 6)
    game(2,1,'won',10,15,1)
    game(2,2,'won',20,25,3)
    # Deliberately overlapping test-only observations stress the strict time boundary.
    game(3,1,'won',0,10,2)
    game(3,2,'lost',5,15,6)
    game(3,3,'won',10,20,3)
    game(3,4,'active',16,None,0)
    path=tmp_path/('changed.parquet' if change_last else 'games.parquet')
    pq.write_table(pa.Table.from_pylist(rows,schema=GAME_SCHEMA),path)
    frame=spark.read.schema(WORD_FLOW_SCHEMA).parquet(str(path))
    return clean_wordflow(frame,'real',AS_OF)


def test_real_windows_time_boundary_and_players(spark,tmp_path):
    result=wordflow_features(fixture_frame(spark,tmp_path),AS_OF).collect()
    rows={row.target_game_id:row for row in result}
    last=rows['1-21']
    assert last.games_before==20
    assert [last[f'n_last_{n}'] for n in (5,10,20)]==[5,10,20]
    assert [last[f'win_rate_last_{n}'] for n in (5,10,20)]==[0,0,.5]
    assert last.avg_guesses_last_5 is None and last.avg_guesses_last_5_missing
    assert last.avg_guesses_last_20==2 and last.avg_guesses_last_20_n==10
    assert last.avg_duration_ms_last_20==300000
    assert last.loss_streak==10 and last.streak==-10
    assert rows['1-16'].trend==-1
    assert rows['1-01'].games_before==0 and rows['1-01'].win_rate_last_5 is None
    assert rows['2-02'].games_before==1 and rows['2-02'].avg_guesses_last_5==1
    assert rows['3-02'].games_before==0  # Earlier start, later completion must not leak.
    assert rows['3-03'].games_before==0  # Equal end/start is also excluded.
    assert rows['3-04'].games_before==2 and rows['3-04'].target_is_win is None
    assert all(row.feature_cutoff_at<row.target_started_at for row in result)


def test_target_outcome_and_future_do_not_change_predictors(spark,tmp_path):
    original=wordflow_features(fixture_frame(spark,tmp_path),AS_OF).where("target_game_id='1-21'").first().asDict()
    changed=wordflow_features(fixture_frame(spark,tmp_path,True),AS_OF).where("target_game_id='1-21'").first().asDict()
    assert original['target_is_win']!=changed['target_is_win']
    for name in ('target_is_win','target_trial_on_win'):
        original.pop(name);changed.pop(name)
    assert original==changed


def test_latest_snapshot_uses_completed_history_not_fake_target(spark,tmp_path):
    rows=wordflow_features(fixture_frame(spark,tmp_path),AS_OF,mode='latest').collect()
    assert len(rows)==3
    assert all(row.target_game_id is None and row.target_is_win is None for row in rows)
    by_player={row.player_id[-1]:row for row in rows}
    assert by_player['1'].games_before==21 and by_player['1'].win_streak==1
    assert by_player['3'].games_before==3  # Active game excluded.


def test_public_rolling_history_has_no_invented_timestamps(spark,tmp_path):
    # A bounded CSV fixture exercises Spark's reader rather than Python worker/RDD creation.
    path=tmp_path/'public.csv'
    path.write_text('source,player_id,game_id,external_game_id,validation_status,target_is_win,target_trial_on_win\n'
                    +'\n'.join(f'extrajeff,extrajeff:u,{i},{i},valid,{1 if i<=10 or i==21 else 0},{2 if i<=10 or i==21 else ""}' for i in range(1,22)),encoding='utf-8')
    frame=spark.read.schema('source string,player_id string,game_id string,external_game_id string,validation_status string,target_is_win int,target_trial_on_win int').option('header',True).csv(str(path))
    last=public_features(frame,AS_OF).where("target_game_id='21'").first()
    assert last.games_before==20 and last.win_rate_last_20==.5 and last.loss_streak==10
    assert last.feature_cutoff_game==20
    assert last.feature_cutoff_at is None and last.target_started_at is None
    assert last.hint_rate_last_20 is None and last.avg_duration_ms_last_20 is None
    assert last.gameplay_chronology_verified is False
    latest=public_features(frame,AS_OF,mode='latest').first()
    assert latest.games_before==21 and latest.target_game_id is None


def test_quality_contract_detects_corruption(spark,tmp_path):
    from pyspark.sql import functions as F
    frame=wordflow_features(fixture_frame(spark,tmp_path),AS_OF)
    assert quality_features(frame)['status']=='PASS'
    broken=frame.withColumn('win_rate_last_5',F.lit(2.0))
    report=quality_features(broken)
    assert report['status']=='FAIL' and report['violations']['invalid_rate_5']>0
    assert not set(PREDICTORS).intersection({'player_id','target_game_id','target_is_win','target_trial_on_win','target_started_at'})

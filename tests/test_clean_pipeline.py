from datetime import datetime, timezone
import csv
import json

import pytest
from pyspark.sql import functions as F
import pyarrow as pa
import pyarrow.parquet as pq

from pipelines.build_features import clean_extra, compare_puzzle, deduplicate, run_clean, spark_session
from pipelines.export_wordflow import GAME_SCHEMA


@pytest.fixture(scope='module')
def spark():
    session = spark_session()
    session.sparkContext.setLogLevel('ERROR')
    yield session
    session.stop()


pytestmark = pytest.mark.spark


def test_extra_validation_and_conflicting_duplicates(spark,tmp_path):
    rows = [
        ('u','1','1',json.dumps(['🟩'*5]),'APPLE'),
        ('u','1','1',json.dumps(['🟩'*5]),'APPLE'),
        ('u','2','6',json.dumps(['⬜'*5]*5+['🟩'*5]),'APPLE'),
        ('u','3','7',json.dumps(['⬜'*5]*6),'APPLE'),
        ('v','1','0','bad','banana'),
        ('v','2',None,None,None),
        ('v','3','1','[]','APPLE'),
        ('','4','1',json.dumps(['🟩'*5]),'APPLE'),
        ('','4','1',json.dumps(['🟩'*5]),'APPLE'),
        ('w','1','1',json.dumps(['🟩'*5]),'APPLE'),
        ('w','1','2',json.dumps(['⬜'*5,'🟩'*5]),'APPLE'),
    ]
    path = tmp_path / 'validation.csv'
    with path.open('w',encoding='utf-8',newline='') as file:
        writer = csv.writer(file)
        writer.writerow(['Username','Game','Trial','processed','target'])
        writer.writerows(rows)
    frame = spark.read.schema('Username string,Game string,Trial string,processed string,target string').option(
        'header',True).option('escape','"').csv(str(path))
    clean = deduplicate(clean_extra(frame))
    # Small, explicitly bounded fixtures only; never collect a real dataset.
    result = clean.orderBy('player_id','game_id').collect()
    assert len(result) == 10
    assert sum(row.validation_status == 'valid' for row in result) == 3
    valid_rows = [row for row in result if row.validation_status == 'valid']
    assert [row.target_trial_on_win for row in valid_rows] == [1,6,None]
    assert valid_rows[2].target_is_win == 0 and valid_rows[2].hint_count is None
    assert all(row.target_is_win is None for row in result if row.validation_status != 'valid')
    assert all('duplicate_conflict' in row.validation_errors for row in result if row.player_id == 'extrajeff:w')
    assert clean.filter(F.col('started_at').isNotNull()).count() == 0


def test_csv_to_parquet_repeatable_and_no_raw_overwrite(spark,tmp_path):
    path = tmp_path / 'extra.csv'
    path.write_text('Username,Game,Trial,processed_text,target\n0,1,1,"[\'🟩🟩🟩🟩🟩\']",APPLE\n',encoding='utf-8')
    as_of = datetime(2026,10,25,tzinfo=timezone.utc)
    first = run_clean(spark,path,tmp_path/'first','extrajeff',as_of)
    second = run_clean(spark,path,tmp_path/'second','extrajeff',as_of)
    assert first['input_rows'] == first['output_rows'] == 1
    assert first['quarantined_rows'] == 0
    assert first['content_checksum'] == second['content_checksum']
    assert run_clean(spark,path,tmp_path/'first','extrajeff',as_of)['reused'] is True
    assert spark.read.parquet(str(tmp_path/'first'/'public_player_game')).count() == 1
    with pytest.raises(ValueError,match='overlap'):
        run_clean(spark,path,path,'extrajeff',as_of)


def test_wordflow_parquet_source_isolation(spark,tmp_path):
    from datetime import timedelta
    now = datetime(2026,10,25,tzinfo=timezone.utc)
    rows = []
    for i,(source,status,count) in enumerate([('real','won',2),('synthetic','won',1),('real','lost',5)],1):
        rows.append({'source':source,'player_id':'00000000-0000-0000-0000-000000000001',
                     'game_id':str(i),'status':status,'difficulty':3,'started_at':now-timedelta(hours=1),
                     'ended_at':now-timedelta(minutes=30),'guess_count':count,'hint_count':0,
                     'elapsed_capped':False,'policy_version':'fixed-v1'})
    raw = tmp_path / 'raw'
    raw.mkdir()
    pq.write_table(pa.Table.from_pylist(rows,schema=GAME_SCHEMA),raw/'games.parquet')
    result = run_clean(spark,raw,tmp_path/'clean','real',now)
    assert result['input_rows'] == result['output_rows'] == 3
    assert result['valid_rows'] == 1 and result['quarantined_rows'] == 2
    cleaned = spark.read.parquet(str(tmp_path/'clean'/'player_game'))
    assert cleaned.where("validation_status='quarantine' AND target_is_win IS NOT NULL").count() == 0


def test_puzzle_release_evidence_does_not_use_api_id():
    response = {'id':271,'days_since_launch':270,'print_date':'2022-03-16','solution':'cater'}
    assert compare_puzzle(270,'cater',response)
    assert not compare_puzzle(271,'cater',response)
    assert not compare_puzzle(270,'apple',response)
    assert not compare_puzzle(270,'cater',{**response,'print_date':'2022-03-17'})

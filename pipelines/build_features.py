"""Week 2 single Spark entrypoint. T09 currently provides the clean stage only."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, datetime, timedelta, timezone
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import sys
from time import perf_counter
import time
import urllib.request

from pyspark import StorageLevel
from pyspark.sql import DataFrame, SparkSession, Window, functions as F, types as T

from pipelines.export_wordflow import as_utc


WORD_FLOW_SCHEMA = T.StructType([
    T.StructField(name, dtype, True) for name, dtype in [
        ('source',T.StringType()),('player_id',T.StringType()),('game_id',T.StringType()),
        ('status',T.StringType()),('difficulty',T.IntegerType()),('started_at',T.TimestampType()),
        ('ended_at',T.TimestampType()),('guess_count',T.IntegerType()),('hint_count',T.IntegerType()),
        ('elapsed_capped',T.BooleanType()),('policy_version',T.StringType()),
    ]])


def spark_session() -> SparkSession:
    os.environ.setdefault('PYSPARK_PYTHON', sys.executable)
    return (SparkSession.builder.master(os.environ.get('SPARK_MASTER','local[2]')).appName('WordFlowWeek2')
            .config('spark.sql.session.timeZone','UTC').config('spark.sql.shuffle.partitions',os.environ.get('SPARK_PARTITIONS','32'))
            .config('spark.driver.bindAddress','127.0.0.1').config('spark.ui.enabled','false')
            .config('spark.driver.host','127.0.0.1')
            .config('spark.sql.ansi.enabled','true').getOrCreate())


def flag_rows(frame: DataFrame, checks: list[tuple[str, object]]) -> DataFrame:
    errors = F.filter(F.array(*[F.when(~F.coalesce(condition,F.lit(False)),F.lit(name))
                              for name, condition in checks]), lambda value: value.isNotNull())
    return frame.withColumn('validation_errors',errors).withColumn('validation_status',
        F.when(F.size('validation_errors') == 0,F.lit('valid')).otherwise(F.lit('quarantine')))


def clean_extra(frame: DataFrame) -> DataFrame:
    feedback_column = 'processed_text' if 'processed_text' in frame.columns else 'processed'
    frame = frame.select(
        F.lit('extrajeff').alias('source'),F.col('Username').alias('external_player_id'),
        F.col('Game').alias('external_game_id'),F.col('Trial').alias('trial_raw'),
        F.col(feedback_column).alias('feedback_raw'),F.col('target').alias('target_raw'),
        F.col('_corrupt_record') if '_corrupt_record' in frame.columns else F.lit(None).cast('string').alias('_corrupt_record'))
    frame = (frame.withColumn('player_id',F.concat(F.lit('extrajeff:'),F.col('external_player_id')))
             .withColumn('game_id',F.col('external_game_id'))
             .withColumn('trial_value',F.expr('try_cast(trial_raw as int)'))
             .withColumn('target_normalized',F.lower(F.trim('target_raw')))
             .withColumn('feedback_rows',F.from_json(F.regexp_replace('feedback_raw',"'",'"'),T.ArrayType(T.StringType()))))
    frame = flag_rows(frame,[
        ('missing_player', F.length(F.trim('external_player_id')) > 0),
        ('invalid_game',F.col('external_game_id').rlike('^[0-9]+$') & F.expr('try_cast(external_game_id as bigint) >= 0')),
        ('invalid_trial',F.col('trial_raw').rlike('^[1-9][0-9]*$') & (F.col('trial_value') > 0)),
        ('invalid_target',F.col('target_normalized').rlike('^[a-z]{5}$')),
        ('invalid_feedback',F.size('feedback_rows').between(1,6) & F.forall('feedback_rows',lambda row:row.rlike('^[🟩🟨⬛⬜]{5}$'))),
        ('trial_feedback_mismatch',F.when(F.col('trial_value').between(1,6),
             (F.size('feedback_rows') == F.col('trial_value')) & (F.expr('try_element_at(feedback_rows,-1)') == '🟩'*5))
             .otherwise((F.size('feedback_rows') == 6) & ~F.array_contains('feedback_rows','🟩'*5))),
        ('corrupt_csv',F.col('_corrupt_record').isNull()),
    ])
    valid = F.col('validation_status') == 'valid'
    return (frame.withColumn('target_is_win',F.when(valid,F.col('trial_value').between(1,6).cast('int')))
            .withColumn('target_trial_on_win',F.when(valid & F.col('trial_value').between(1,6),F.col('trial_value')))
            .withColumn('game_order_status',F.lit('UNVERIFIED'))
            .withColumn('started_at',F.lit(None).cast('timestamp'))
            .withColumn('ended_at',F.lit(None).cast('timestamp'))
            .withColumn('hint_count',F.lit(None).cast('int'))
            .withColumn('duration_ms',F.lit(None).cast('long')))


def clean_wordflow(frame: DataFrame, source: str, as_of) -> DataFrame:
    frame = frame.filter(F.col('started_at') <= F.lit(as_of))
    uuid = '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
    identity = F.col('player_id').rlike(uuid) if source == 'real' else F.col('player_id').startswith('syn_')
    terminal = F.col('status').isin('won','lost','abandoned')
    frame = flag_rows(frame,[
        ('source_mismatch',F.col('source') == source),('invalid_player',identity),
        ('missing_game',F.length('game_id') > 0),('invalid_status',F.col('status').isin('active','won','lost','abandoned')),
        ('invalid_difficulty',F.col('difficulty').between(1,5)),('invalid_guesses',F.col('guess_count').between(0,6)),
        ('invalid_hints',F.col('hint_count') >= 0),
        ('invalid_end',F.when(terminal,F.col('ended_at').isNotNull() & (F.col('ended_at') >= F.col('started_at')) &
                           (F.col('ended_at') <= F.lit(as_of))).otherwise(F.col('ended_at').isNull())),
        ('invalid_outcome_count',F.when(F.col('status') == 'lost',F.col('guess_count') == 6)
           .when(F.col('status') == 'won',F.col('guess_count').between(1,6))
           .when(F.col('status') == 'active',F.col('guess_count') < 6).otherwise(F.lit(True))),
    ])
    valid = F.col('validation_status') == 'valid'
    return (frame.withColumn('target_is_win',F.when(valid & F.col('status').isin('won','lost'),(F.col('status') == 'won').cast('int')))
            .withColumn('target_trial_on_win',F.when(valid & (F.col('status') == 'won'),F.col('guess_count')))
            .withColumn('duration_ms',F.when(terminal,(F.col('ended_at').cast('double')-F.col('started_at').cast('double'))*1000).cast('long')))


def deduplicate(frame: DataFrame) -> DataFrame:
    original_columns = sorted(frame.columns)
    frame = frame.withColumn('_row_hash',F.sha2(F.to_json(F.struct(*original_columns)),256))
    grouped = frame.groupBy('source','player_id','game_id').agg(F.count('*').alias('input_copies'),F.countDistinct('_row_hash').alias('_variants'))
    joined = frame.join(grouped,['source','player_id','game_id'],'left')
    window = Window.partitionBy('source','player_id','game_id').orderBy('_row_hash')
    joined = joined.withColumn('_rank',F.row_number().over(window))
    # Keep all conflicting variants quarantined; collapse only identical valid-key retries.
    joined = joined.filter((F.col('_rank') == 1) | (F.col('_variants') > 1) |
                           (F.col('validation_status') != 'valid') |
                           F.col('player_id').isNull() | F.col('game_id').isNull())
    conflict = F.col('_variants') > 1
    return (joined.withColumn('validation_errors',F.when(conflict,F.array_union('validation_errors',F.array(F.lit('duplicate_conflict')))).otherwise(F.col('validation_errors')))
            .withColumn('validation_status',F.when(conflict,F.lit('quarantine')).otherwise(F.col('validation_status')))
            .withColumn('target_is_win',F.when(~conflict,F.col('target_is_win')))
            .withColumn('target_trial_on_win',F.when(~conflict,F.col('target_trial_on_win')))
            .drop('_rank','_variants','_row_hash'))


def input_fingerprint(path: Path) -> str:
    digest = sha256()
    files = [path] if path.is_file() else sorted(p for p in path.rglob('*') if p.is_file())
    for file in files:
        digest.update((file.name if path.is_file() else file.relative_to(path).as_posix()).encode())
        with file.open('rb') as stream:
            digest.update(file_digest(stream,'sha256').digest())
    return digest.hexdigest()


def compare_puzzle(game: int, expected: str, response: dict) -> bool:
    """Verify puzzle publication index, never a player's actual play timestamp."""
    published = (date(2021,6,19) + timedelta(days=game)).isoformat()
    return (response.get('days_since_launch') == game and response.get('print_date') == published
            and response.get('solution','').lower() == expected)


def verify_order(spark: SparkSession, input_path: Path, output: Path, fetch=None) -> dict:
    manifest = json.loads((input_path/'manifest.json').read_text(encoding='utf-8'))
    if manifest['source'] != 'extrajeff':
        raise ValueError('Puzzle-order verification is for ExtraJeff only')
    dataset = input_path/manifest['dataset']
    if input_fingerprint(dataset) != manifest['output_sha256']:
        raise ValueError('Clean dataset integrity check failed')
    if output.exists():
        previous = json.loads(output.read_text(encoding='utf-8'))
        if previous.get('dataset_sha256') != manifest['output_sha256']:
            raise FileExistsError('Verification belongs to another dataset; no evidence overwritten')
        if previous.get('status') == 'VERIFIED_PUZZLE_RELEASE_ORDER':
            return previous
    else:
        previous = {'checks':[]}
    games = (spark.read.parquet(str(dataset.resolve())).filter("validation_status='valid'")
             .groupBy('external_game_id').agg(F.collect_set('target_normalized').alias('targets')))
    count = games.count()
    if count > 1000:
        raise ValueError('Too many puzzle IDs for a bounded online metadata audit')
    # At most 1000 aggregate puzzle records, not raw player-game data.
    mapping = sorted(games.limit(1000).collect(),key=lambda row:int(row.external_game_id))
    cached = {row['game']:row for row in previous['checks'] if row.get('match')}
    def check(row):
        game = int(row.external_game_id)
        if game in cached:
            return cached[game]
        published = (date(2021,6,19)+timedelta(days=game)).isoformat()
        url = 'https://www.nytimes.com/svc/wordle/v2/'+published+'.json'
        if len(row.targets) != 1:
            return {'game':game,'match':False,'error':'conflicting targets'}
        try:
            if fetch is None:
                time.sleep(.25)
                with urllib.request.urlopen(url,timeout=30) as response:
                    data = json.load(response)
            else:
                data = fetch(url)
            return {'game':game,'url':url,'expected_target':row.targets[0],
                    'days_since_launch':data.get('days_since_launch'),'print_date':data.get('print_date'),
                    'solution':data.get('solution'),'match':compare_puzzle(game,row.targets[0],data)}
        except (OSError,ValueError) as error:
            return {'game':game,'url':url,'match':False,'error':str(error)}
    checks = []
    result = {'dataset_sha256':manifest['output_sha256'],'puzzle_count':count,
              'status':'INCOMPLETE','basis':'puzzle publication index, not gameplay timestamps',
              'gameplay_chronology_verified':False,'checks':checks}
    output.parent.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        for row in pool.map(check,mapping):
            checks.append(row)
            if len(checks)%20 == 0:
                output.write_text(json.dumps(result,indent=2),encoding='utf-8')
                print(f'Verified puzzle metadata {len(checks)}/{count}',file=sys.stderr,flush=True)
    result['matched_puzzles'] = sum(row['match'] for row in checks)
    result['status'] = 'VERIFIED_PUZZLE_RELEASE_ORDER' if count and result['matched_puzzles']==count else 'CONDITIONAL'
    output.write_text(json.dumps(result,indent=2),encoding='utf-8')
    return result


def metric_features(events: DataFrame) -> DataFrame:
    """Bounded history windows; target outcomes never enter the history inputs."""
    order = Window.partitionBy('source','player_id').orderBy('_history_key')
    past = order.rangeBetween(Window.unboundedPreceding,-1)
    output = events.withColumn('games_before',F.count('_win').over(past))
    previous = F.last('_win',ignorenulls=True).over(past)
    last_loss = F.max(F.when(F.col('_win') == 0,F.col('_history_seq'))).over(past)
    last_win = F.max(F.when(F.col('_win') == 1,F.col('_history_seq'))).over(past)
    output = output.withColumn('streak',F.when(previous == 1,F.col('games_before')-F.coalesce(last_loss,F.lit(0)))
                              .when(previous == 0,-(F.col('games_before')-F.coalesce(last_win,F.lit(0)))).otherwise(F.lit(0)))
    output = (output.withColumn('win_streak',F.greatest('streak',F.lit(0)))
              .withColumn('loss_streak',F.greatest(-F.col('streak'),F.lit(0)))
              .withColumn('recent_difficulty',F.last('_difficulty',ignorenulls=True).over(past))
              .withColumn('feature_cutoff_at',F.max('_ended_at').over(past))
              .withColumn('feature_cutoff_game',F.max('_puzzle_game').over(past)))
    metrics = []
    for n in (5,10,20):
        window = order.rangeBetween(-2*n,-1)
        output = (output.withColumn(f'n_last_{n}',F.count('_win').over(window))
                  .withColumn(f'wins_last_{n}',F.coalesce(F.sum('_win').over(window),F.lit(0)))
                  .withColumn(f'win_rate_last_{n}',F.avg('_win').over(window)))
        for name, column in [('avg_guesses','_trial'),('avg_duration_ms','_duration'),
                             ('hint_rate','_hint'),('difficulty','_difficulty')]:
            feature = f'{name}_last_{n}'
            output = (output.withColumn(feature,F.avg(column).over(window))
                      .withColumn(feature+'_n',F.count(column).over(window)))
            metrics.append(feature)
        stability = f'result_std_last_{n}'
        output = output.withColumn(stability,F.when(F.col(f'n_last_{n}')>=2,F.stddev_pop('_win').over(window)))
        metrics.extend([f'win_rate_last_{n}',stability])
    for feature in metrics:
        output = output.withColumn(feature+'_missing',F.col(feature).isNull())
    output = (output.withColumn('trend',F.when(F.col('n_last_10')>=10,
             F.col('win_rate_last_5')-(F.col('wins_last_10')-F.col('wins_last_5'))/(F.col('n_last_10')-F.col('n_last_5'))))
              .withColumn('history_available',F.col('games_before')>0)
              .withColumn('feature_schema_version',F.lit('history-v1')))
    output = output.filter('_is_target')
    # Real cold starts still have an explicit boundary strictly before game start.
    output = output.withColumn('feature_cutoff_at',F.coalesce('feature_cutoff_at',
        F.col('target_started_at')-F.expr('INTERVAL 1 MICROSECOND')))
    return output.select(*[name for name in output.columns if not name.startswith('_')])


def public_features(frame: DataFrame, as_of, mode='train') -> DataFrame:
    valid = frame.filter("validation_status='valid' AND target_is_win IS NOT NULL")
    published = F.date_add(F.lit('2021-06-19').cast('date'),F.col('external_game_id').cast('int'))
    valid = valid.filter(published<=F.lit(as_of.date()))
    order = Window.partitionBy('source','player_id').orderBy(F.col('external_game_id').cast('long'))
    events = valid.select(
        'source','player_id',F.col('game_id').alias('target_game_id'),'target_is_win','target_trial_on_win',
        F.lit(None).cast('int').alias('candidate_difficulty'),F.lit(None).cast('timestamp').alias('target_started_at'),
        F.lit(None).cast('timestamp').alias('target_ended_at'),
        published.alias('target_puzzle_release_date'),
        F.col('target_is_win').alias('_win'),F.col('target_trial_on_win').cast('double').alias('_trial'),
        F.lit(None).cast('double').alias('_duration'),F.lit(None).cast('double').alias('_hint'),
        F.lit(None).cast('double').alias('_difficulty'),F.lit(None).cast('timestamp').alias('_ended_at'),
        F.col('external_game_id').cast('long').alias('_puzzle_game'),
        F.row_number().over(order).cast('long').alias('_history_seq'),F.lit(mode=='train').alias('_is_target'))
    events = events.withColumn('_history_key',F.col('_history_seq')*2)
    if mode == 'latest':
        snapshots = events.groupBy('source','player_id').agg(F.max('_history_seq').alias('_n'))
        values = {'source':F.col('source'),'player_id':F.col('player_id'),
                  '_history_key':F.col('_n')*2+1,'_history_seq':F.col('_n')+1,'_is_target':F.lit(True)}
        snapshots = snapshots.select(*[values.get(field.name,F.lit(None).cast(field.dataType)).alias(field.name)
                                       for field in events.schema.fields])
        events = events.unionByName(snapshots)
    return (metric_features(events).withColumn('history_order_basis',F.lit('verified_puzzle_release_order'))
            .withColumn('gameplay_chronology_verified',F.lit(False)))


def wordflow_features(frame: DataFrame, as_of, mode='train') -> DataFrame:
    valid = frame.filter("validation_status='valid'").filter(F.col('started_at')<=F.lit(as_of))
    history = valid.filter("target_is_win IS NOT NULL").filter(F.col('ended_at')<=F.lit(as_of))
    history = history.select('source','player_id',F.lit(None).cast('string').alias('target_game_id'),
        F.lit(None).cast('int').alias('target_is_win'),F.lit(None).cast('int').alias('target_trial_on_win'),
        F.lit(None).cast('int').alias('candidate_difficulty'),F.lit(None).cast('timestamp').alias('target_started_at'),
        F.lit(None).cast('timestamp').alias('target_ended_at'),
        F.lit(None).cast('date').alias('target_puzzle_release_date'),
        F.col('target_is_win').alias('_win'),F.col('target_trial_on_win').cast('double').alias('_trial'),
        F.col('duration_ms').cast('double').alias('_duration'),(F.col('hint_count')>0).cast('double').alias('_hint'),
        F.col('difficulty').cast('double').alias('_difficulty'),F.col('ended_at').alias('_ended_at'),
        F.lit(None).cast('long').alias('_puzzle_game'),F.col('ended_at').alias('_event_time'),
        F.lit(1).alias('_kind'),F.col('game_id').alias('_event_id'),F.lit(False).alias('_is_target'))
    if mode == 'train':
        targets = valid.select('source','player_id',F.col('game_id').alias('target_game_id'),'target_is_win',
            'target_trial_on_win',F.col('difficulty').alias('candidate_difficulty'),F.col('started_at').alias('target_started_at'),F.col('ended_at').alias('target_ended_at'),
            F.lit(None).cast('date').alias('target_puzzle_release_date'),F.col('started_at').alias('_event_time'),
            F.col('game_id').alias('_event_id'))
    else:
        targets = valid.select('source','player_id').distinct().select('source','player_id',
            F.lit(None).cast('string').alias('target_game_id'),F.lit(None).cast('int').alias('target_is_win'),
            F.lit(None).cast('int').alias('target_trial_on_win'),F.lit(None).cast('int').alias('candidate_difficulty'),
            F.lit(None).cast('timestamp').alias('target_started_at'),F.lit(None).cast('timestamp').alias('target_ended_at'),F.lit(None).cast('date').alias('target_puzzle_release_date'),
            F.lit(as_of).alias('_event_time'),F.lit('snapshot').alias('_event_id'))
    targets = targets.withColumn('_kind',F.lit(0)).withColumn('_is_target',F.lit(True))
    # Equal-time targets precede history ends: ended_at == started_at is excluded.
    targets = targets.select(*[F.col(field.name) if field.name in targets.columns else
                               F.lit(None).cast(field.dataType).alias(field.name) for field in history.schema.fields])
    timeline = Window.partitionBy('source','player_id').orderBy('_event_time','_kind','_event_id').rowsBetween(
        Window.unboundedPreceding,Window.currentRow)
    events = history.unionByName(targets).withColumn('_history_seq',F.count('_win').over(timeline))
    events = events.withColumn('_history_key',F.col('_history_seq')*2+F.when(F.col('_is_target'),1).otherwise(0))
    return (metric_features(events).withColumn('history_order_basis',F.lit('ended_at_before_target_started_at'))
            .withColumn('gameplay_chronology_verified',F.lit(True))
            .withColumn('snapshot_as_of',F.lit(as_of)))


def run_features(spark: SparkSession, input_path: Path, output: Path, as_of, mode='train') -> dict:
    if output.resolve()==input_path.resolve() or output.resolve().is_relative_to(input_path.resolve()):
        raise ValueError('Feature output must not overwrite or nest inside the clean input')
    manifest = json.loads((input_path/'manifest.json').read_text(encoding='utf-8'))
    dataset = input_path/manifest['dataset']
    if input_fingerprint(dataset) != manifest['output_sha256']:
        raise ValueError('Clean input checksum mismatch')
    signature = {'input_sha256':manifest['output_sha256'],'source':manifest['source'],
                 'as_of':as_of.isoformat(),'mode':mode,'feature_schema_version':'history-v1'}
    output_manifest = output/'manifest.json'
    if output.exists():
        if output_manifest.exists():
            previous = json.loads(output_manifest.read_text(encoding='utf-8'))
            if all(previous.get(key)==value for key,value in signature.items()) and input_fingerprint(output/'player_game_features')==previous['output_sha256']:
                return {**previous,'reused':True}
        raise FileExistsError('Feature output exists; no data overwritten')
    started = perf_counter()
    frame = spark.read.parquet(str(dataset.resolve()))
    if manifest['source']=='extrajeff':
        proof = json.loads((input_path/'order_verification.json').read_text(encoding='utf-8'))
        if proof.get('dataset_sha256')!=manifest['output_sha256'] or proof.get('status')!='VERIFIED_PUZZLE_RELEASE_ORDER':
            raise ValueError('Verified puzzle-release ordering evidence is required')
        features = public_features(frame,as_of,mode)
    else:
        features = wordflow_features(frame,as_of,mode)
    features = features.persist(StorageLevel.DISK_ONLY)
    try:
        summary = features.agg(F.count('*').alias('rows'),
            F.sum(F.xxhash64(F.to_json(F.struct(*sorted(features.columns)))).cast('decimal(38,0)')).alias('content_checksum')).first().asDict()
        summary['content_checksum'] = str(summary['content_checksum'])
        output.mkdir(parents=True)
        features.write.mode('errorifexists').parquet(str((output/'player_game_features').resolve()))
        metadata = {**signature,**summary,'output_sha256':input_fingerprint(output/'player_game_features'),
                    'runtime_seconds':round(perf_counter()-started,3),'stage':'features',
                    'ordering_basis':'verified_puzzle_release_order' if manifest['source']=='extrajeff' else 'UTC gameplay timestamps',
                    'public_actual_play_times_available':False}
        output_manifest.write_text(json.dumps(metadata,indent=2),encoding='utf-8')
        return metadata
    finally:
        features.unpersist()


PREDICTORS = ['candidate_difficulty','games_before','streak','win_streak','loss_streak',
              'recent_difficulty','trend','history_available']
for _n in (5,10,20):
    PREDICTORS += [f'n_last_{_n}',f'wins_last_{_n}',f'win_rate_last_{_n}',f'win_rate_last_{_n}_missing',
                   f'result_std_last_{_n}',f'result_std_last_{_n}_missing']
    for _metric in ('avg_guesses','avg_duration_ms','hint_rate','difficulty'):
        PREDICTORS += [f'{_metric}_last_{_n}',f'{_metric}_last_{_n}_n',f'{_metric}_last_{_n}_missing']


def quality_features(frame: DataFrame) -> dict:
    checks = {
        'negative_history':F.col('games_before')<0,
        'invalid_streak':F.abs('streak')>F.col('games_before'),
        'invalid_trend':F.col('trend').isNotNull() & ~F.col('trend').between(-1,1),
        'real_time_leakage':(F.col('source')!='extrajeff') & F.col('target_started_at').isNotNull() &
                            (F.col('feature_cutoff_at').isNull() | (F.col('feature_cutoff_at')>=F.col('target_started_at'))),
        'public_order_leakage':(F.col('source')=='extrajeff') & F.col('target_game_id').isNotNull() &
                              (F.col('feature_cutoff_game')>=F.col('target_game_id').cast('long')),
        'invented_public_times':(F.col('source')=='extrajeff') &
             (F.col('target_started_at').isNotNull() | F.col('feature_cutoff_at').isNotNull()),
    }
    for n in (5,10,20):
        checks[f'invalid_window_{n}'] = ~F.col(f'n_last_{n}').between(0,n) | (F.col(f'n_last_{n}')>F.col('games_before'))
        checks[f'invalid_wins_{n}'] = (F.col(f'wins_last_{n}')<0) | (F.col(f'wins_last_{n}')>F.col(f'n_last_{n}'))
        rate = F.col(f'win_rate_last_{n}')
        checks[f'invalid_rate_{n}'] = rate.isNotNull() & ~rate.between(0,1)
        for metric in ('avg_guesses','avg_duration_ms','hint_rate','difficulty'):
            name=f'{metric}_last_{n}';value=F.col(name)
            bounds={'avg_guesses':(1,6),'avg_duration_ms':(0,1e15),'hint_rate':(0,1),'difficulty':(1,5)}[metric]
            checks[name+'_bounds'] = value.isNotNull() & ~value.between(*bounds)
            checks[name+'_missing_flag'] = F.col(name+'_missing') != value.isNull()
            checks[name+'_invalid_n'] = ~F.col(name+'_n').between(0,n) | (F.col(name+'_n')>F.col(f'n_last_{n}'))
        checks[f'invented_public_hint_time_{n}'] = (F.col('source')=='extrajeff') & (
            F.col(f'hint_rate_last_{n}').isNotNull() | F.col(f'avg_duration_ms_last_{n}').isNotNull())
    expressions=[F.count('*').alias('rows'),F.countDistinct('player_id').alias('players')]
    expressions += [F.sum(F.when(F.coalesce(condition,F.lit(False)),1).otherwise(0)).alias(name) for name,condition in checks.items()]
    expressions += [F.sum(F.when(F.col('games_before')>=n,1).otherwise(0)).alias(f'rows_history_ge_{n}') for n in (1,5,10,20)]
    values=frame.agg(*expressions).first().asDict()
    violations={name:int(values.pop(name) or 0) for name in checks}
    violations['duplicate_keys']=frame.groupBy('source','player_id','target_game_id').count().filter('count>1').count()
    labels=[row.asDict() for row in frame.groupBy('target_is_win').count().collect()]
    difficulty=[row.asDict() for row in frame.groupBy('candidate_difficulty').count().collect()]
    return {'status':'PASS' if not any(violations.values()) else 'FAIL','counts':values,
            'violations':violations,'labels':labels,'difficulty_counts':difficulty,
            'predictor_columns':PREDICTORS,'excluded_from_X':['player_id','source','target_game_id','target_is_win',
                'target_trial_on_win','target_started_at','target_ended_at','target_puzzle_release_date',
                'feature_cutoff_at','feature_cutoff_game','history_order_basis','gameplay_chronology_verified']}


def run_quality(spark: SparkSession,input_path: Path,output: Path) -> dict:
    manifest=json.loads((input_path/'manifest.json').read_text())
    dataset=input_path/'player_game_features'
    if input_fingerprint(dataset)!=manifest['output_sha256']:
        raise ValueError('Feature input checksum mismatch')
    result=quality_features(spark.read.parquet(str(dataset.resolve())))
    result['dataset_sha256']=manifest['output_sha256']
    output.write_text(json.dumps(result,indent=2),encoding='utf-8')
    return result


def split_features(frame: DataFrame,train_before,validation_before,as_of,seed=42) -> DataFrame:
    if not train_before<validation_before<=as_of:
        raise ValueError('Require train-before < validation-before <= as-of')
    public=F.col('source')=='extrajeff'
    point=F.when(public,F.col('target_puzzle_release_date').cast('timestamp')).otherwise(F.col('target_started_at'))
    known=F.col('target_is_win').isNotNull() & (public | (F.col('target_ended_at').isNotNull() & (F.col('target_ended_at')<=F.lit(as_of))))
    split=(F.when(point>F.lit(as_of),'after_as_of').when(~known,'unlabeled')
           .when((point<F.lit(train_before)) & ~public & (F.col('target_ended_at')>=F.lit(train_before)),'purged')
           .when((point>=F.lit(train_before)) & (point<F.lit(validation_before)) & ~public & (F.col('target_ended_at')>=F.lit(validation_before)),'purged')
           .when(point<F.lit(train_before),'train').when(point<F.lit(validation_before),'validation').otherwise('test'))
    bucket=F.pmod(F.xxhash64('source','player_id',F.lit(seed)),F.lit(100))
    return (frame.withColumn('temporal_split',split)
            .withColumn('player_split',F.when(bucket<80,'train').when(bucket<90,'validation').otherwise('test'))
            .withColumn('split_time_basis',F.when(public,F.lit('puzzle_release_day_bucket')).otherwise(F.lit('actual_gameplay_start_and_label_availability'))))


def run_split(spark: SparkSession,input_path: Path,output: Path,train_before,validation_before,as_of,seed=42) -> dict:
    manifest=json.loads((input_path/'manifest.json').read_text())
    dataset=input_path/'player_game_features'
    if input_fingerprint(dataset)!=manifest['output_sha256']:
        raise ValueError('Feature checksum mismatch')
    signature={'input_sha256':manifest['output_sha256'],'train_before':train_before.isoformat(),
               'validation_before':validation_before.isoformat(),'as_of':as_of.isoformat(),'seed':seed}
    if output.exists():
        previous=json.loads((output/'manifest.json').read_text())
        if all(previous.get(k)==v for k,v in signature.items()) and input_fingerprint(output/'training_data')==previous['output_sha256']:
            return {**previous,'reused':True}
        raise FileExistsError('Split output exists; no data overwritten')
    started=perf_counter()
    frame=split_features(spark.read.parquet(str(dataset.resolve())),train_before,validation_before,as_of,seed).persist(StorageLevel.DISK_ONLY)
    try:
        counts={row.temporal_split:row['count'] for row in frame.groupBy('temporal_split').count().collect()}
        players=[row.asDict() for row in frame.groupBy('player_split').agg(F.countDistinct('player_id').alias('players'),F.count('*').alias('rows')).collect()]
        labels=[row.asDict() for row in frame.groupBy('temporal_split','target_is_win').count().collect()]
        duplicate_keys=frame.groupBy('source','player_id','target_game_id').count().filter('count>1').count()
        player_overlap=frame.groupBy('source','player_id').agg(F.countDistinct('player_split').alias('splits')).filter('splits>1').count()
        if duplicate_keys or player_overlap:
            raise ValueError('Split key uniqueness or player holdout isolation failed')
        output.mkdir(parents=True)
        writer=frame.write.mode('errorifexists')
        if sum(counts.values()):
            writer=writer.partitionBy('temporal_split')
        writer.parquet(str((output/'training_data').resolve()))
        label_sets={name:{r['target_is_win'] for r in labels if r['temporal_split']==name and r['target_is_win'] is not None} for name in ('train','validation','test')}
        metadata={**signature,'stage':'split','source':manifest['source'],'temporal_counts':counts,
                  'player_holdout':players,'labels':labels,'duplicate_keys':duplicate_keys,'player_overlap':player_overlap,
                  'ready_for_binary_model_evaluation':all(label_sets[name]=={0,1} for name in label_sets),
                  'predictor_columns':PREDICTORS,'output_sha256':input_fingerprint(output/'training_data'),
                  'runtime_seconds':round(perf_counter()-started,3),
                  'evaluation_basis':'puzzle release order; actual play/label times unobserved' if manifest['source']=='extrajeff' else 'UTC gameplay with label-availability purge',
                  'preprocessing_fitted':False}
        (output/'manifest.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8')
        return metadata
    finally:
        frame.unpersist()


def run_clean(spark: SparkSession, input_path: Path, output: Path, source: str, as_of, mode='train') -> dict:
    started = perf_counter()
    input_path, output = input_path.resolve(), output.resolve()
    if not input_path.exists():
        raise FileNotFoundError(input_path)
    if output == input_path or output.is_relative_to(input_path) or input_path.is_relative_to(output):
        raise ValueError('Input/output must not overlap')
    signature = {'input_sha256':input_fingerprint(input_path),'source':source,'as_of':as_of.isoformat(),
                 'mode':mode,'clean_schema_version':'clean-v1'}
    manifest = output / 'manifest.json'
    if output.exists():
        if manifest.exists():
            prior = json.loads(manifest.read_text(encoding='utf-8'))
            if all(prior.get(key) == value for key,value in signature.items()) and input_fingerprint(output / prior['dataset']) == prior['output_sha256']:
                return {**prior,'reused':True}
        raise FileExistsError('Output exists or is incomplete; no data overwritten')
    if source == 'extrajeff':
        with input_path.open(encoding='utf-8-sig',newline='') as file:
            headers = next(csv.reader(file))
        if not {'Username','Game','Trial','target'}.issubset(headers) or not {'processed','processed_text'}.intersection(headers):
            raise ValueError('ExtraJeff CSV schema mismatch')
        schema = T.StructType([T.StructField(name,T.StringType(),True) for name in headers+['_corrupt_record']])
        raw = spark.read.schema(schema).option('header',True).option('encoding','UTF-8').option('escape','"').csv(str(input_path))
        clean = clean_extra(raw)
    else:
        raw = spark.read.schema(WORD_FLOW_SCHEMA).parquet(str(input_path / 'games.parquet'))
        clean = clean_wordflow(raw,source,as_of)
    input_rows = raw.count()
    selected_rows = clean.count()
    clean = (deduplicate(clean).withColumn('clean_schema_version',F.lit('clean-v1'))
             .withColumn('ingested_at',F.lit(datetime.now(timezone.utc))).persist(StorageLevel.DISK_ONLY))
    try:
        summary = clean.agg(F.count('*').alias('output_rows'),
                            F.sum(F.when(F.col('validation_status') == 'quarantine',1).otherwise(0)).alias('quarantined_rows'),
                            F.sum(F.when(F.array_contains('validation_errors','duplicate_conflict'),1).otherwise(0)).alias('duplicate_conflict_rows'),
                            F.sum(F.xxhash64(F.to_json(F.struct(*sorted(set(clean.columns)-{'ingested_at'})))).cast('decimal(38,0)')).alias('content_checksum')).first().asDict()
        summary['content_checksum'] = str(summary['content_checksum'])
        summary['quarantined_rows'] = summary['quarantined_rows'] or 0
        summary['duplicate_conflict_rows'] = summary['duplicate_conflict_rows'] or 0
        output.mkdir(parents=True)
        dataset = 'public_player_game' if source == 'extrajeff' else 'player_game'
        clean.write.mode('errorifexists').parquet(str(output / dataset))
        metadata = {**signature,**summary,'input_rows':input_rows,'dataset':dataset,
                    'excluded_after_as_of':input_rows-selected_rows,
                    'collapsed_identical_rows':selected_rows-summary['output_rows'],
                    'valid_rows':summary['output_rows']-summary['quarantined_rows'],
                    'output_sha256':input_fingerprint(output / dataset),
                    'runtime_seconds':round(perf_counter()-started,3),'spark_version':spark.version,
                    'stage':'clean','game_order_status':'UNVERIFIED' if source=='extrajeff' else 'UTC timestamps',
                    'history_features_created':False}
        manifest.write_text(json.dumps(metadata,indent=2),encoding='utf-8')
        return metadata
    finally:
        clean.unpersist()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--source',choices=['real','synthetic','extrajeff'],default='real')
    parser.add_argument('--as-of',type=as_utc)
    parser.add_argument('--mode',choices=['train','latest'],default='train')
    parser.add_argument('--train-before',type=as_utc)
    parser.add_argument('--validation-before',type=as_utc)
    parser.add_argument('--seed',type=int,default=42)
    parser.add_argument('--stage',choices=['clean','verify-order','features','quality','split'],default='clean')
    args = parser.parse_args()
    spark = spark_session()
    try:
        if args.stage == 'split':
            if args.as_of is None or args.train_before is None or args.validation_before is None:
                parser.error('--as-of, --train-before and --validation-before are required for split')
            print(json.dumps(run_split(spark,args.input,args.output,args.train_before,args.validation_before,args.as_of,args.seed),indent=2))
        elif args.stage == 'quality':
            result=run_quality(spark,args.input,args.output)
            print(json.dumps(result,indent=2))
            if result['status']!='PASS':
                raise SystemExit(1)
        elif args.stage == 'verify-order':
            result = verify_order(spark,args.input,args.output)
            print(json.dumps({key:value for key,value in result.items() if key!='checks'},indent=2))
            if result['status'] != 'VERIFIED_PUZZLE_RELEASE_ORDER':
                raise SystemExit(1)
        else:
            if args.as_of is None:
                parser.error('--as-of is required for the clean stage')
            if args.stage=='features':
                print(json.dumps(run_features(spark,args.input,args.output,args.as_of,args.mode),indent=2))
            else:
                print(json.dumps(run_clean(spark,args.input,args.output,args.source,args.as_of,args.mode),indent=2))
    finally:
        spark.stop()


if __name__ == '__main__':
    main()

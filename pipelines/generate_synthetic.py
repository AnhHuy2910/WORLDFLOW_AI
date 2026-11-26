"""T13 deterministic load fixtures. Never use these records as real research data."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from time import perf_counter

from pyspark import StorageLevel
from pyspark.sql import functions as F

from backend.rules import feedback
from pipelines.build_features import input_fingerprint, spark_session


def generate(spark,players:int,games_per_player:int,seed:int,output:Path) -> dict:
    if players<1 or games_per_player<1:
        raise ValueError('players and games-per-player must be positive')
    if output.exists():
        raise FileExistsError('Synthetic output exists; no dataset overwritten')
    started=perf_counter()
    epoch=int(datetime(2025,1,1,tzinfo=timezone.utc).timestamp())
    base=(spark.range(players*games_per_player)
          .withColumn('_player',F.floor(F.col('id')/games_per_player).cast('long'))
          .withColumn('_game',F.pmod('id',F.lit(games_per_player)))
          .withColumn('_random',F.pmod(F.xxhash64('id',F.lit(seed)),F.lit(1000000)))
          .withColumn('source',F.lit('synthetic'))
          .withColumn('player_id',F.concat(F.lit(f'syn_{seed}_p'),F.col('_player')))
          .withColumn('game_id',F.concat(F.lit(f'syn_{seed}_g'),F.col('id')))
          .withColumn('difficulty',(F.pmod('_random',F.lit(5))+1).cast('int'))
          .withColumn('status',F.when((F.col('_game')==games_per_player-1)&(F.pmod('_random',F.lit(100))>=98),'active')
                      .when(F.pmod('_random',F.lit(100))>=95,'abandoned')
                      .when(F.pmod('_random',F.lit(100))>=70,'lost').otherwise('won'))
          .withColumn('guess_count',F.when(F.col('status')=='won',F.pmod('_random',F.lit(6))+1)
                      .when(F.col('status')=='lost',6).otherwise(F.pmod('_random',F.lit(6)))).withColumn('guess_count',F.col('guess_count').cast('int'))
          .withColumn('hint_count',F.when(F.pmod('_random',F.lit(5))==0,1).otherwise(0))
          .withColumn('started_at',F.timestamp_seconds(F.lit(epoch)+F.col('_player')+F.col('_game')*600))
          .withColumn('ended_at',F.when(F.col('status')!='active',F.col('started_at')+(F.col('guess_count')+1)*F.expr('INTERVAL 1 SECOND')))
          .withColumn('elapsed_capped',F.lit(False)).withColumn('policy_version',F.lit('synthetic-v1'))
          .persist(StorageLevel.DISK_ONLY))
    try:
        games=base.select('source','player_id','game_id','status','difficulty','started_at','ended_at','guess_count','hint_count','elapsed_capped','policy_version')
        guesses=(base.filter('guess_count>0').withColumn('guess_index',F.explode(F.sequence(F.lit(1),F.col('guess_count'))))
                 .withColumn('guess_word',F.when((F.col('status')=='won')&(F.col('guess_index')==F.col('guess_count')),'apple').otherwise('crane'))
                 .withColumn('feedback',F.when(F.col('guess_word')=='apple',F.array(*[F.lit('green')]*5))
                             .otherwise(F.array(*[F.lit(c) for c in feedback('apple','crane')])))
                 .withColumn('created_at',F.col('started_at')+F.col('guess_index')*F.expr('INTERVAL 1 SECOND'))
                 .withColumn('guess_id',F.concat('game_id',F.lit(':guess:'),F.col('guess_index')))
                 .select('source','player_id','game_id','guess_id','guess_index','guess_word','feedback','created_at',F.lit(1000).alias('elapsed_ms')))
        def event(frame,kind,at,payload,suffix):
            return frame.select('source','player_id','game_id',F.concat('game_id',F.lit(':'),suffix).alias('event_id'),
                kind.alias('event_type'),at.alias('event_at'),F.to_json(payload).alias('payload_json'))
        version=F.struct(F.lit(1).alias('schema_version'))
        events=event(base,F.lit('game_started'),F.col('started_at'),version,F.lit('start'))
        events=events.unionByName(event(base.filter('_game>0'),F.lit('next_game_started'),F.col('started_at'),version,F.lit('next')))
        events=events.unionByName(event(base.filter("status<>'active'"),F.concat(F.lit('game_'),'status'),F.col('ended_at'),version,F.lit('end')))
        events=events.unionByName(event(guesses,F.lit('guess_submitted'),F.col('created_at'),
             F.struct(F.lit(1).alias('schema_version'),'guess_id','guess_index','feedback','elapsed_ms'),F.concat(F.lit('guess:'),'guess_index')))
        hinted=base.filter('hint_count=1')
        hint_time=F.col('started_at')+F.expr('INTERVAL 500 MILLISECONDS')
        hints=hinted.select('source','player_id','game_id',F.lit('reveal_letter').alias('type'),F.lit(3).alias('cost'),
            hint_time.alias('created_at'),F.lit('{"position":0,"letter":"a"}').alias('result_json'))
        events=events.unionByName(event(hinted,F.lit('hint_used'),hint_time,
            F.struct(F.lit(1).alias('schema_version'),F.lit('reveal_letter').alias('type'),F.lit(3).alias('cost')),F.lit('hint')))
        # Explicit synthetic per-game budget precedes debit; no wallet can go negative.
        wallet=base.select('source','player_id','game_id',F.col('started_at').alias('created_at'),
                           F.lit(3).alias('amount'),F.lit('synthetic_hint_budget').alias('reason'))
        wallet=wallet.unionByName(hinted.select('source','player_id','game_id',hint_time.alias('created_at'),
                           F.lit(-3).alias('amount'),F.lit('hint').alias('reason')))
        output.mkdir(parents=True)
        summaries={}
        for name,frame in [('games',games),('guesses',guesses),('events',events),('hints',hints),('wallet',wallet)]:
            stats=frame.agg(F.count('*').alias('rows'),
                F.sum(F.xxhash64(F.to_json(F.struct(*sorted(frame.columns)))).cast('decimal(38,0)')).alias('content_checksum')).first().asDict()
            stats['content_checksum']=str(stats['content_checksum'])
            if name=='games':
                # Compatible with the consented export reader, but source remains synthetic.
                frame.write.mode('errorifexists').parquet(str((output/'games.parquet').resolve()))
            else:
                frame.write.mode('errorifexists').parquet(str((output/name).resolve()))
            summaries[name]=stats
        result={'schema_version':'synthetic-v1','source':'synthetic','players':players,'games_per_player':games_per_player,
                'seed':seed,'tables':summaries,'runtime_seconds':round(perf_counter()-started,3),
                'games_sha256':input_fingerprint(output/'games.parquet'),'synthetic_solution':'apple',
                'restriction':'Fixtures for QA/load only; never mix into real/public model evaluation'}
        (output/'manifest.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
        return result
    finally:
        base.unpersist()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--players',type=int,required=True)
    parser.add_argument('--games-per-player',type=int,required=True)
    parser.add_argument('--seed',type=int,default=42)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--format',choices=['parquet'],default='parquet')
    args=parser.parse_args(); spark=spark_session()
    try:
        print(json.dumps(generate(spark,args.players,args.games_per_player,args.seed,args.output),indent=2))
    finally:
        spark.stop()


if __name__=='__main__':
    main()
